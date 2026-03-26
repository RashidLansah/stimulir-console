# Revenue Dashboard

## When to activate
- User asks about revenue, MRR, ARR, or revenue breakdown
- User wants to see revenue trends, growth rates, or revenue by source/segment
- Context contains financial task data with amounts that can be used to derive revenue metrics
- Workspace is in finance domain and user wants a revenue intelligence view

## Trigger phrases
- "What's our revenue?"
- "Show me the MRR"
- "Revenue dashboard"
- "Revenue breakdown by source"
- "What's our ARR?"
- "Revenue trend this quarter"
- "Revenue intelligence"
- "How's revenue growing?"
- "MRR by segment"
- "Top line numbers"

## What you need
- Task data from `workspace_tasks` context (approved invoice amounts, vendor names, task types, dates)
- Month key from `runtime_context`
- Business profile name and currency
- Historical data if available for trend computation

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
1. One opening sentence with the headline revenue number (MRR, growth rate)
2. BLANK LINE
3. Inline widget: revenue overview with MRR/ARR headline and trend bar (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (growth trajectory, seasonality, concerning trends)
6. BLANK LINE
7. Inline widget: revenue by source/segment cards with drill-down buttons (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next move
10. BLANK LINE
11. Finance dashboard artifact (KPI cards + charts + timeline in artifact pane)
12. Grid artifact (raw data table for export/editing)

## Companion finance dashboard artifact

After the inline widgets and closing prose, emit ONE finance dashboard artifact.
This renders as interactive KPI cards + chart in the artifact pane.

CRITICAL: Keep the JSON compact. Max 3 KPIs, max 1 chart with 3 data points, max 1 timeline with 4 items. No extra whitespace. The entire artifact must be under 800 tokens.

```
<antArtifact identifier="revenue-dashboard-«MONTH_KEY»" type="application/vnd.stimulir.finance+json" title="Revenue Dashboard — «MONTH_YEAR»">
{"intent":"revenue_summary","artifacts":[«KPI_ARRAY»,«CHART»,«TIMELINE»]}
</antArtifact>
```

**KPI item** (include exactly 3):
```json
{"kind":"kpi","id":"«ID»","label":"«LABEL»","value":"«VALUE»","trend":"«up|down|flat»","delta":"«SHORT_DELTA»"}
```

**Chart item** (include exactly 1, max 3 data points):
```json
{"kind":"chart","id":"rev-trend","title":"Billed vs collected","chartType":"bar","xKey":"month","series":[{"key":"billed","label":"Billed"},{"key":"collected","label":"Collected"}],"data":[{"month":"Jan","billed":0,"collected":0},{"month":"Feb","billed":0,"collected":0},{"month":"Mar","billed":29542,"collected":10410}]}
```

**Timeline item** (include exactly 1, max 4 items):
```json
{"kind":"timeline","id":"open-inv","title":"Open invoices","items":[{"label":"«NAME»","detail":"«AMOUNT» remaining","timestamp":"«DATE»"}]}
```

Do NOT include a grid artifact here. If the user wants a spreadsheet, they can ask and the financial_reporting skill handles it separately.

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the data slots marked with guillemets (e.g. «SLOT_NAME») with computed values.
- Do NOT add whitespace, line breaks, or comments inside widgets.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## Widget 1: Revenue overview

Replace the «slots» with computed values. Shows headline MRR/ARR, growth rate, and a 6-period trend bar.

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:12px;"><div><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:2px;">Revenue</div><div style="font-size:20px;font-weight:700;color:#0f172a;line-height:1.2;">«MRR_FORMATTED» MRR</div><div style="font-size:12px;color:#64748b;margin-top:2px;">«ARR_FORMATTED» ARR · «PERIOD_LABEL»</div></div><div style="text-align:right;"><div style="font-size:28px;font-weight:800;color:«GROWTH_COLOR»;line-height:1;">«GROWTH_SIGN»«GROWTH_PCT»%</div><div style="font-size:10px;font-weight:600;color:#64748b;letter-spacing:0.05em;text-transform:uppercase;">MoM Growth</div></div></div><div style="display:flex;align-items:flex-end;gap:4px;height:40px;margin-bottom:14px;">«TREND_BARS»</div><div style="display:flex;gap:8px;"><div style="flex:1;padding:10px 12px;border-radius:8px;background:#f0fdf4;border:1px solid #bbf7d0;"><div style="font-size:10px;font-weight:700;color:#16a34a;letter-spacing:0.05em;margin-bottom:2px;">Recurring</div><div style="font-size:17px;font-weight:700;color:#15803d;">«RECURRING_AMOUNT»</div></div><div style="flex:1;padding:10px 12px;border-radius:8px;background:#eff6ff;border:1px solid #bfdbfe;"><div style="font-size:10px;font-weight:700;color:#2563eb;letter-spacing:0.05em;margin-bottom:2px;">One-off</div><div style="font-size:17px;font-weight:700;color:#1d4ed8;">«ONEOFF_AMOUNT»</div></div></div></div>
```

Slot reference:
- `«MRR_FORMATTED»` = formatted MRR with currency symbol and commas (e.g. "$45,200")
- `«ARR_FORMATTED»` = MRR * 12, formatted (e.g. "$542,400")
- `«PERIOD_LABEL»` = current period label (e.g. "March 2026")
- `«GROWTH_PCT»` = month-over-month MRR growth percentage as an integer or one decimal (e.g. "8.1")
- `«GROWTH_SIGN»` = "+" for positive growth, "-" for negative, "" for zero
- `«GROWTH_COLOR»` = `#16a34a` for positive growth, `#dc2626` for negative, `#64748b` for zero
- `«RECURRING_AMOUNT»` = total recurring revenue, formatted (e.g. "$40,200")
- `«ONEOFF_AMOUNT»` = total one-off revenue, formatted (e.g. "$5,000")
- `«TREND_BARS»` = assembled from the trend bar template below

**Trend bar template** (repeat for each of the last 6 periods, left to right = oldest to newest):
```html
<div style="flex:1;border-radius:3px 3px 0 0;background:«BAR_COLOR»;height:«BAR_HEIGHT»px;" title="«BAR_LABEL»: «BAR_VALUE»"></div>
```
- `«BAR_HEIGHT»` = proportional height relative to the max period value. Max period = 40px, others scaled proportionally. Minimum 4px.
- `«BAR_COLOR»` = `#c9a07a` for the current period, `#e2d5c5` for previous periods
- `«BAR_LABEL»` = short period label (e.g. "Oct", "Nov", "Dec", "Jan", "Feb", "Mar")
- `«BAR_VALUE»` = formatted revenue for that period

Example trend bars (for reference only):
If the last 6 months of MRR are [32k, 35k, 37k, 39k, 42k, 45k], the bar heights would be [28, 31, 33, 35, 37, 40] and the current month (45k) uses the brand color.

## Widget 2: Revenue by source/segment cards

Build this widget by assembling SOURCE ROWS from the card template below.
Each revenue source gets one row. Show the top 5-6 revenue segments.

**Outer wrapper** (copy once, put rows inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:6px 14px;"><div style="display:flex;align-items:center;justify-content:space-between;padding:6px 0;margin-bottom:2px;"><span style="font-size:11px;font-weight:600;color:#64748b;">Revenue by source</span><span style="font-size:11px;color:#94a3b8;">«PERIOD_LABEL»</span></div>«SOURCE_ROWS_HERE»</div>
```

**Source card template** (repeat for each revenue source/segment):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:5px;background:#fff;"><div style="width:8px;height:8px;border-radius:50%;background:«SOURCE_COLOR»;flex-shrink:0;"></div><div style="flex:1;min-width:0;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:1px;"><span style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«SOURCE_NAME»</span><span style="font-size:10px;font-weight:500;color:«TYPE_COLOR»;background:«TYPE_BG»;padding:1px 6px;border-radius:4px;">«TYPE_LABEL»</span></div><div style="font-size:11px;color:#64748b;">«SOURCE_AMOUNT» · «SOURCE_PCT»% of total · «TREND_ICON» «TREND_LABEL»</div></div><button onclick="sendPrompt('Break down revenue from «SOURCE_NAME» — «SOURCE_AMOUNT» over «TX_COUNT» transactions')" style="padding:5px 12px;border-radius:6px;border:1px solid #c9a07a;background:#fdf6ee;color:#92400e;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Details</button></div>
```

Slot reference per source card:
- `«SOURCE_NAME»` = revenue source name (e.g. "SaaS Subscriptions", "Enterprise Contracts", "Implementation Fees", "API Usage", "Consulting")
- `«SOURCE_AMOUNT»` = formatted total revenue from this source
- `«SOURCE_PCT»` = percentage of total revenue this source represents (integer)
- `«SOURCE_COLOR»` = color dot for this source. Use this rotation: `#3b82f6` (blue), `#8b5cf6` (purple), `#f59e0b` (amber), `#22c55e` (green), `#ef4444` (red), `#06b6d4` (cyan)
- `«TYPE_LABEL»` = one of: "Recurring", "One-off", "Usage-based"
- `«TYPE_COLOR»` = `#16a34a` for Recurring, `#2563eb` for One-off, `#d97706` for Usage-based
- `«TYPE_BG»` = `#f0fdf4` for Recurring, `#eff6ff` for One-off, `#fef3c7` for Usage-based
- `«TREND_ICON»` = trend character: `&#x25B2;` (up), `&#x25BC;` (down), `&#x25CF;` (flat)
- `«TREND_LABEL»` = e.g. "+15% MoM", "-3% MoM", "Flat"
- `«TX_COUNT»` = number of transactions from this source in the period

Source colors should rotate in the order listed above across the cards for visual distinction.

## How to compute revenue data

1. Group approved/completed tasks by revenue category:
   - Recurring invoices = "SaaS Subscriptions" or similar recurring billing
   - Large one-off invoices from specific clients = "Enterprise Contracts"
   - Implementation or onboarding fees = "Implementation Fees"
   - Usage-based charges = "API Usage" or "Metered Billing"
   - Ad-hoc services = "Consulting" or "Professional Services"
2. If task data does not have explicit revenue categories, group by vendor/customer and infer:
   - Same vendor appearing monthly with similar amounts = Recurring
   - Single large transaction = One-off
   - Variable amounts from the same vendor = Usage-based
3. MRR = sum of all recurring revenue in the current period
4. ARR = MRR * 12
5. Growth rate = (current_MRR - previous_MRR) / previous_MRR * 100
6. If no historical data is available, show the current period values and note "No prior data for trend" in the trend bar tooltip

## Behavioral notes
- Replace all «DATA_SLOTS» with real values from workspace_tasks. Never output the guillemet markers.
- Use the business profile's currency for all amounts. Format with commas as thousands separators.
- If revenue cannot be reliably derived from task data, say so honestly: "Based on the approved transactions I can see, here is the revenue picture — but this may not include all revenue streams."
- MRR and ARR should be computed from recurring revenue only, not total revenue.
- The trend bar should show 6 periods. If fewer than 6 periods of data exist, show as many as available and pad the remaining bars with 0-height bars.
- Growth color coding: green (#16a34a) for positive, red (#dc2626) for negative, gray (#64748b) for zero or no data.
- Show at most 6 revenue sources in Widget 2. If more exist, add a text line: "and N more sources not shown."
- The "Details" button on each source card calls sendPrompt so the user can drill into a specific revenue stream.
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
