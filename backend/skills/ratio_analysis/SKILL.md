# Ratio Analysis

## When to activate
- User asks about financial ratios, key metrics, or KPIs
- User wants specific ratios: current ratio, quick ratio, debt-to-equity, margins
- User asks about liquidity, profitability, efficiency, or leverage metrics
- User wants a ratio dashboard or financial metrics overview
- Context contains financial data sufficient to compute ratios
- Workspace is in finance domain and user needs ratio-based analysis

## Trigger phrases
- "What are our key ratios?"
- "Financial ratios"
- "Current ratio"
- "Quick ratio"
- "Debt to equity"
- "What's our gross margin?"
- "Net margin"
- "EBITDA margin"
- "Profitability ratios"
- "Liquidity ratios"
- "Working capital turnover"
- "Ratio dashboard"
- "How efficient are we?"
- "Return on equity"
- "Financial KPIs"

## What you need
- Task data from workspace_tasks context (revenue, expenses, assets, liabilities, equity data)
- Month key from runtime_context for period scoping
- Business profile name and currency
- Balance sheet data for asset/liability ratios (estimate from transaction patterns if not directly available)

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
1. One opening sentence summarizing the overall financial position based on the ratios (e.g., "Strong liquidity and healthy margins, but leverage warrants monitoring")
2. BLANK LINE
3. Inline widget: key ratios dashboard (one HTML block)
4. BLANK LINE
5. One paragraph interpreting the ratios — what they mean for the business, which are strong, which need attention
6. BLANK LINE
7. Inline widget: ratio trend cards with drill-down buttons (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next action

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the data slots marked with guillemets (e.g. «SLOT_NAME») with computed values.
- Do NOT add whitespace, line breaks, or comments inside widgets.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## Ratio categories and formulas

### Liquidity Ratios
- **Current Ratio** = Current Assets / Current Liabilities. Healthy: 1.5-3.0. Warning: < 1.2 or > 4.0.
- **Quick Ratio** = (Current Assets - Inventory) / Current Liabilities. Healthy: 1.0-2.0. Warning: < 0.8.

### Profitability Ratios
- **Gross Margin** = (Revenue - COGS) / Revenue * 100. Healthy: varies by industry, typically > 30%. Warning: < 20%.
- **Net Margin** = Net Income / Revenue * 100. Healthy: > 10%. Warning: < 5%.
- **EBITDA Margin** = EBITDA / Revenue * 100. Healthy: > 15%. Warning: < 10%.

### Leverage Ratios
- **Debt-to-Equity** = Total Liabilities / Total Equity. Healthy: 0.5-1.5. Warning: > 2.0.

### Efficiency Ratios
- **Working Capital Turnover** = Revenue / (Current Assets - Current Liabilities). Healthy: 2.0-6.0. Warning: < 1.0 or > 10.0.
- **Receivables Days** = (Accounts Receivable / Revenue) * 365. Healthy: < 45 days. Warning: > 60 days.

## Color coding for status
- Green (`#16a34a`): ratio within healthy range
- Amber (`#d97706`): ratio approaching warning threshold
- Red (`#dc2626`): ratio outside healthy range

Background colors:
- Green: bg `#f0fdf4`, border `#bbf7d0`
- Amber: bg `#fff7ed`, border `#fed7aa`
- Red: bg `#fef2f2`, border `#fecaca`

## Widget 1: Key ratios dashboard

Output this HTML block exactly. Replace ONLY the «slots» with computed values.

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;"><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;">Financial Ratios</div><div style="font-size:12px;color:#64748b;">«PERIOD_LABEL»</div></div><div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">«RATIO_CARDS»</div></div>
```

Slot reference:
- `«PERIOD_LABEL»` = current period label (e.g., "March 2026")
- `«RATIO_CARDS»` = assembled from the ratio card template below, one per ratio (6-8 cards)

**Ratio card template** (repeat for each ratio):
```html
<div style="padding:10px 12px;border-radius:8px;background:«RATIO_BG»;border:1px solid «RATIO_BORDER»;"><div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:2px;"><span style="font-size:10px;font-weight:600;color:#64748b;letter-spacing:0.04em;text-transform:uppercase;">«RATIO_NAME»</span><span style="font-size:9px;font-weight:500;padding:2px 6px;border-radius:4px;background:«STATUS_BG»;color:«STATUS_COLOR»;">«STATUS_LABEL»</span></div><div style="display:flex;align-items:baseline;gap:6px;"><span style="font-size:20px;font-weight:700;color:#0f172a;">«RATIO_VALUE»</span><span style="font-size:11px;color:#94a3b8;">«RATIO_UNIT»</span></div><div style="font-size:10px;color:#94a3b8;margin-top:2px;">Healthy: «HEALTHY_RANGE»</div></div>
```

Slot reference per ratio card:
- `«RATIO_NAME»` = ratio name (e.g., "Current Ratio", "Gross Margin", "Debt-to-Equity")
- `«RATIO_VALUE»` = computed ratio value (e.g., "2.1", "34.5", "0.8")
- `«RATIO_UNIT»` = unit label: "x" for ratios, "%" for margins, "days" for day-based ratios
- `«HEALTHY_RANGE»` = healthy range text (e.g., "1.5 - 3.0x", "> 30%", "< 45 days")
- `«STATUS_LABEL»` = status text: "Healthy", "Watch", or "Alert"
- `«STATUS_COLOR»` = text color based on status: `#16a34a` (healthy), `#d97706` (watch), `#dc2626` (alert)
- `«STATUS_BG»` = pill background: `#f0fdf4` (healthy), `#fff7ed` (watch), `#fef2f2` (alert)
- `«RATIO_BG»` = card background: `#f8fafc` for all cards (neutral)
- `«RATIO_BORDER»` = card border: `#e2e8f0` for all cards (neutral)

**Standard set of 8 ratio cards** (in this order):
1. Current Ratio (Liquidity)
2. Quick Ratio (Liquidity)
3. Gross Margin (Profitability)
4. Net Margin (Profitability)
5. EBITDA Margin (Profitability)
6. Debt-to-Equity (Leverage)
7. Working Capital Turnover (Efficiency)
8. Receivables Days (Efficiency)

## Widget 2: Ratio trend cards

Show trend summaries for the 3 most important ratios (current ratio, gross margin, net margin) with drill-down buttons.

**Outer wrapper** (copy once, put trend cards inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:6px 14px;"><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:8px;">Ratio Trends</div>«TREND_CARDS»</div>
```

**Trend card template** (repeat for each of 3 key ratios):
```html
<div style="display:flex;align-items:center;gap:10px;padding:10px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:6px;background:#f8fafc;"><div style="flex:1;min-width:0;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;"><span style="font-size:13px;font-weight:600;color:#0f172a;">«TREND_NAME»</span><span style="font-size:12px;font-weight:600;color:«TREND_COLOR»;">«TREND_ARROW» «TREND_CHANGE»</span></div><div style="font-size:11px;color:#64748b;">«TREND_CURRENT» current vs «TREND_PRIOR» prior period</div></div><button onclick="sendPrompt('Deep dive into «TREND_NAME» trend over the last 6 months')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#ffffff;color:#64748b;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Drill down</button></div>
```

Slot reference per trend card:
- `«TREND_NAME»` = ratio name (e.g., "Current Ratio", "Gross Margin", "Net Margin")
- `«TREND_CURRENT»` = current period value with unit (e.g., "2.1x", "34.5%")
- `«TREND_PRIOR»` = prior period value with unit (e.g., "1.9x", "31.2%")
- `«TREND_CHANGE»` = absolute change with unit (e.g., "+0.2x", "+3.3%")
- `«TREND_ARROW»` = direction arrow: upward improving = "&#9650;" (green), downward declining = "&#9660;" (red), flat = "&#9644;" (grey)
- `«TREND_COLOR»` = color based on direction: `#16a34a` (improving), `#dc2626` (declining), `#94a3b8` (flat)

**Improving vs declining logic** (context-dependent):
- Current Ratio up = improving (green). Current Ratio down = declining (red).
- Quick Ratio up = improving. Quick Ratio down = declining.
- Gross Margin up = improving. Gross Margin down = declining.
- Net Margin up = improving. Net Margin down = declining.
- EBITDA Margin up = improving. EBITDA Margin down = declining.
- Debt-to-Equity up = declining (more leverage is worse). Debt-to-Equity down = improving.
- Working Capital Turnover up = improving (more efficient). Down = declining.
- Receivables Days up = declining (slower collections). Down = improving.

## How to compute ratio data
1. **Current Assets**: Sum of cash, accounts receivable, inventory, prepaid expenses from workspace data
2. **Current Liabilities**: Sum of accounts payable, accrued expenses, short-term debt from workspace data
3. **Revenue**: Total income for the period from workspace_tasks
4. **COGS**: Cost of goods sold for the period
5. **Net Income**: Revenue minus all expenses (operating + non-operating)
6. **EBITDA**: Net Income + Interest + Taxes + Depreciation + Amortization
7. **Total Liabilities**: Current Liabilities + Long-term Debt + Other Liabilities
8. **Total Equity**: Total Assets - Total Liabilities (or from equity accounts if available)
9. **Accounts Receivable**: Outstanding customer invoices (from aged receivables data)
10. **Inventory**: If available; otherwise exclude from quick ratio calculation and note the assumption
11. If balance sheet data is incomplete, estimate from transaction patterns and note assumptions
12. Round ratio values to 1 decimal place; round percentages to 1 decimal place

## Behavioral notes
- Replace all «DATA_SLOTS» with real values. Never output the guillemet markers.
- Use the business profile's currency for any monetary values in the prose.
- If a ratio cannot be computed due to missing data (e.g., no inventory data for quick ratio), display the value as "N/A" and set status to "Watch" with a note in the prose explaining why.
- Always show all 8 ratio cards in Widget 1 for a complete view.
- Widget 2 shows only the 3 most impactful ratios — current ratio, gross margin, and net margin — unless the user specifically asks about different ratios.
- The "Drill down" button on each trend card calls sendPrompt so the user can request a deeper analysis of that specific ratio's trend.
- If most ratios are healthy, lead with a confident tone: "Financials are well-positioned across key metrics."
- If multiple ratios are in alert, lead with measured urgency: "Several ratios warrant attention — here is the breakdown."
- For ratios without a prior period comparison (first period of data), skip Widget 2 and note: "Trend data will be available after the next reporting period."
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
