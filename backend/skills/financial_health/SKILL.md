# Financial Health

## When to activate
- User asks about financial health, health score, or risk assessment
- User wants to check for anomalies, unusual spending, or cash flow warnings
- User asks "how healthy are we" or wants a financial checkup
- Context contains task data with amounts, vendors, and statuses for analysis
- Workspace is in finance domain and user wants a diagnostic view

## Trigger phrases
- "What's our financial health?"
- "Run a health check"
- "Financial checkup"
- "How healthy are our finances?"
- "What's our financial score?"
- "Any anomalies?"
- "Unusual spending?"
- "Cash health check"
- "Spending analysis"
- "Risk assessment"

## What you need
- Task data from `workspace_tasks` context (amounts, vendors, task types, statuses, dates)
- Month key from `runtime_context`
- Business profile name and currency
- Historical data if available for trend/anomaly detection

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
1. One opening sentence with the headline health score and overall assessment (healthy/attention needed/at risk)
2. BLANK LINE
3. Inline widget: financial health scorecard (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (key strengths, areas of concern, notable patterns)
6. BLANK LINE
7. Inline widget: alert cards for flagged anomalies (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next move

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the data slots marked with guillemets (e.g. «SLOT_NAME») with computed values.
- Do NOT add whitespace, line breaks, or comments inside widgets.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## Health score dimensions

The overall health score (0-100) is computed from 4 dimensions, each scored 0-100:
1. **Liquidity** — cash position relative to short-term obligations; based on cash inflow vs outflow ratio
2. **Profitability** — revenue vs expenses trend; based on approved income vs expense tasks
3. **Efficiency** — operational efficiency; based on task completion rate and processing speed
4. **Cash management** — cash flow timing and predictability; based on payment timing patterns

Color coding:
- Green (`#16a34a`): score > 70
- Amber (`#d97706`): score 40-70
- Red (`#dc2626`): score < 40

Overall score = weighted average: Liquidity 30%, Profitability 25%, Efficiency 20%, Cash management 25%.

## Widget 1: Financial health scorecard

Output this HTML block exactly. Replace ONLY the «slots» with computed values.

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:12px;"><div><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:2px;">Financial Health</div><div style="font-size:20px;font-weight:700;color:#0f172a;line-height:1.2;">«PERIOD_LABEL»</div><div style="font-size:12px;color:#64748b;margin-top:2px;">«ASSESSMENT_LABEL»</div></div><div style="text-align:right;"><div style="font-size:28px;font-weight:800;color:«SCORE_COLOR»;line-height:1;">«OVERALL_SCORE»</div><div style="font-size:10px;font-weight:600;color:#64748b;letter-spacing:0.05em;text-transform:uppercase;">Health Score</div></div></div><div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">«DIMENSION_CARDS»</div></div>
```

Slot reference:
- `«PERIOD_LABEL»` = current period label (e.g. "March 2026")
- `«ASSESSMENT_LABEL»` = overall assessment text: "Looking healthy" (>70), "Needs attention" (40-70), "At risk" (<40)
- `«OVERALL_SCORE»` = overall health score as integer (0-100)
- `«SCORE_COLOR»` = color based on overall score: `#16a34a` (>70), `#d97706` (40-70), `#dc2626` (<40)
- `«DIMENSION_CARDS»` = assembled from the dimension card template below

**Dimension card template** (repeat for each of the 4 dimensions):
```html
<div style="padding:10px 12px;border-radius:8px;background:«DIM_BG»;border:1px solid «DIM_BORDER»;"><div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;"><span style="font-size:10px;font-weight:700;color:«DIM_COLOR»;letter-spacing:0.05em;text-transform:uppercase;">«DIM_NAME»</span><span style="font-size:14px;font-weight:700;color:«DIM_COLOR»;">«DIM_SCORE»</span></div><div style="height:4px;border-radius:2px;background:#e2e8f0;overflow:hidden;"><div style="height:100%;width:«DIM_SCORE»%;border-radius:2px;background:«DIM_COLOR»;"></div></div></div>
```

Slot reference per dimension card:
- `«DIM_NAME»` = dimension name (e.g. "Liquidity", "Profitability", "Efficiency", "Cash Mgmt")
- `«DIM_SCORE»` = dimension score as integer (0-100)
- `«DIM_COLOR»` = color based on dimension score: `#16a34a` (>70), `#d97706` (40-70), `#dc2626` (<40)
- `«DIM_BG»` = background based on score: `#f0fdf4` (>70), `#fff7ed` (40-70), `#fef2f2` (<40)
- `«DIM_BORDER»` = border based on score: `#bbf7d0` (>70), `#fed7aa` (40-70), `#fecaca` (<40)

## Widget 2: Alert cards

Build this widget by assembling ALERT ROWS from the template below.
Show anomalies and warnings detected from the data. If no anomalies are found, skip this widget and say "No anomalies detected this period."

**Outer wrapper** (copy once, put rows inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:6px 14px;"><div style="display:flex;align-items:center;justify-content:space-between;padding:6px 0;margin-bottom:2px;"><span style="font-size:11px;font-weight:600;color:#64748b;">Alerts &amp; Anomalies</span><span style="font-size:11px;color:#94a3b8;">«N_ALERTS» flagged</span></div>«ALERT_ROWS_HERE»</div>
```

**Warning alert row** (amber — spending spike, unusual vendor, timing issue):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #f59e0b;border-radius:8px;margin-bottom:5px;background:#fefce8;"><div style="width:24px;height:24px;border-radius:50%;background:#fef3c7;display:flex;align-items:center;justify-content:center;flex-shrink:0;"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#d97706" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg></div><div style="flex:1;min-width:0;"><div style="font-size:13px;font-weight:600;color:#92400e;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«ALERT_TITLE»</div><div style="font-size:11px;color:#b45309;">«ALERT_DETAIL»</div></div><button onclick="sendPrompt('Investigate: «ALERT_TITLE»')" style="padding:5px 12px;border-radius:6px;border:1px solid #f59e0b;background:#fef3c7;color:#b45309;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Investigate</button></div>
```

**Critical alert row** (red — cash flow risk, significant anomaly):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #ef4444;border-radius:8px;margin-bottom:5px;background:#fef2f2;"><div style="width:24px;height:24px;border-radius:50%;background:#fee2e2;display:flex;align-items:center;justify-content:center;flex-shrink:0;"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#dc2626" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="15" y1="9" x2="9" y2="15"></line><line x1="9" y1="9" x2="15" y2="15"></line></svg></div><div style="flex:1;min-width:0;"><div style="font-size:13px;font-weight:600;color:#991b1b;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«ALERT_TITLE»</div><div style="font-size:11px;color:#dc2626;">«ALERT_DETAIL»</div></div><button onclick="sendPrompt('Investigate: «ALERT_TITLE»')" style="padding:5px 12px;border-radius:6px;border:1px solid #ef4444;background:#fee2e2;color:#dc2626;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Investigate</button></div>
```

Slot reference per alert row:
- `«ALERT_TITLE»` = short title (e.g. "Spending spike: Marketing +45%", "New vendor: MegaCorp Ltd", "Cash flow warning")
- `«ALERT_DETAIL»` = one-line detail (e.g. "GBP 2,300 above average for this category", "First transaction — GBP 5,000 on 15 Mar", "Outflows exceed inflows by GBP 8,200 this month")
- `«N_ALERTS»` = total number of alerts

## How to detect anomalies

Analyze the task data for these patterns:
1. **Spending spike** (warning): A category's total is 30%+ above its average. Compare current month's vendor/category totals to historical averages.
2. **New vendor** (warning): A vendor appearing for the first time with a transaction above the business's median transaction value.
3. **Duplicate payments** (warning): Same vendor + same amount appearing more than once in the period.
4. **Cash flow warning** (critical): Total outflows exceed total inflows by more than 20% in the period.
5. **Large single transaction** (warning): Any single transaction exceeding 3x the median transaction value.
6. **Late payments** (warning): Tasks that have been pending for more than 14 days.

Use warning (amber) for items 1, 2, 3, 5, 6. Use critical (red) for item 4.

## How to compute health scores

1. **Liquidity (0-100)**: Based on inflow-to-outflow ratio. Ratio >= 1.5 = 100, ratio 1.0-1.5 scales 60-100, ratio 0.7-1.0 scales 30-60, ratio < 0.7 = score 0-30.
2. **Profitability (0-100)**: Based on net margin (income - expenses) / income. Margin >= 20% = 100, margin 10-20% scales 60-100, margin 0-10% scales 30-60, negative margin = 0-30.
3. **Efficiency (0-100)**: Based on task completion rate. Rate >= 90% = 100, 70-90% scales 60-100, 50-70% scales 30-60, < 50% = 0-30.
4. **Cash management (0-100)**: Based on average days to process tasks. <= 3 days = 100, 3-7 days scales 60-100, 7-14 days scales 30-60, > 14 days = 0-30.

If insufficient data exists for a dimension, score it at 50 (neutral) and note the uncertainty.

## Behavioral notes
- Replace all «DATA_SLOTS» with real values. Never output the guillemet markers.
- Use the business profile's currency for all amounts.
- If the overall health score is above 80, lead with positive framing: "Your finances are looking strong."
- If the score is below 40, lead with urgency but not panic: "There are some areas that need attention."
- Show at most 6 alert cards. If more anomalies are detected, add: "and N more alerts not shown."
- The "Investigate" button on each alert calls sendPrompt so the user can drill into the specific issue.
- If no anomalies are found, skip Widget 2 entirely and note: "No anomalies detected for this period — clean bill of health."
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
