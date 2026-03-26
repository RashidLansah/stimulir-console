# Vendor Analysis

## When to activate
- User asks about vendor spend, top vendors, supplier breakdown, or recurring charges
- Context contains task data with vendor names and amounts across multiple transactions
- Workspace is in finance domain and user wants to understand spending patterns by vendor

## Trigger phrases
- "Who do we pay the most?"
- "Show me vendor breakdown"
- "What's the spending by vendor?"
- "Top vendors this month"
- "Any recurring charges?"
- "Vendor analysis for March"
- "Where's the money going?"

## What you need
- Task data from workspace_tasks context (vendor names, amounts, frequencies, task types)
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
1. One opening sentence summarizing total vendor count, total spend, and the top vendor
2. BLANK LINE
3. Inline widget: vendor spend overview with stacked bars (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (concentration risk, recurring vs one-off, unusual patterns)
6. BLANK LINE
7. Inline widget: vendor detail cards with analyze buttons (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next move (e.g., review a specific vendor, investigate a spike)

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the data slots marked with the « » delimiters.
- The label constants ("Vendor Spend", "vendors", "total", etc.) are baked into the template. Do NOT retype them outside the template.
- Do NOT add whitespace, line breaks, or comments. Do NOT change colors, fonts, or sizes.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## Widget 1: Vendor spend overview

Output this HTML block exactly. Replace ONLY the «slots» with computed values.

**Slots:**
- `«PERIOD_LABEL»` — e.g. "March 2026"
- `«TOTAL_VENDORS»` — integer count of unique vendors
- `«TOTAL_SPEND»` — formatted currency string e.g. "GBP 4,230.50"
- `«VENDOR_ROWS»` — assembled from the vendor bar row template below

**Outer wrapper** (copy once, put vendor bar rows inside at «VENDOR_ROWS»):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:12px;"><div><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:2px;">Vendor Spend</div><div style="font-size:20px;font-weight:700;color:#0f172a;line-height:1.2;">«PERIOD_LABEL»</div><div style="font-size:12px;color:#64748b;margin-top:2px;">«TOTAL_VENDORS» vendors · «TOTAL_SPEND» total</div></div></div><div style="display:flex;flex-direction:column;gap:6px;">«VENDOR_ROWS»</div></div>
```

**Vendor bar row template** (repeat for each of the top N vendors, max 6):

Slots per row:
- `«VENDOR_NAME»` — vendor display name
- `«VENDOR_AMOUNT»` — formatted currency string e.g. "GBP 1,200.00"
- `«BAR_WIDTH_PCT»` — percentage width relative to the top vendor (top vendor = 100%, others proportional). Integer, no % sign.

```html
<div style="display:flex;align-items:center;gap:8px;"><div style="width:100px;font-size:12px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex-shrink:0;">«VENDOR_NAME»</div><div style="flex:1;height:18px;border-radius:4px;background:#f1f5f9;overflow:hidden;"><div style="height:100%;width:«BAR_WIDTH_PCT»%;border-radius:4px;background:linear-gradient(90deg,#c9a07a,#f97316);"></div></div><div style="font-size:11px;font-weight:600;color:#64748b;white-space:nowrap;flex-shrink:0;">«VENDOR_AMOUNT»</div></div>
```

Example with real data (for reference only — do not include this in output):
`«PERIOD_LABEL»`->`March 2026` `«TOTAL_VENDORS»`->`12` `«TOTAL_SPEND»`->`GBP 4,230.50` Then 4 vendor bar rows with `«BAR_WIDTH_PCT»` values like 100, 72, 45, 18.

## Widget 2: Vendor detail cards

Build this widget by assembling VENDOR CARD ROWS from the card template below.
Show the same top N vendors (max 6) used in Widget 1, with added detail.

**Slots:**
- `«PERIOD_LABEL»` — same period label as Widget 1
- `«TOTAL_VENDORS»` — same count as Widget 1
- `«TOTAL_SPEND»` — same total as Widget 1
- `«VENDOR_ROWS»` — assembled from the vendor card template below

**Outer wrapper** (copy once, put vendor card rows inside at «VENDOR_ROWS»):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:8px;">Vendor Details · «TOTAL_VENDORS» vendors · «TOTAL_SPEND»</div><div style="display:flex;flex-direction:column;gap:6px;">«VENDOR_ROWS»</div></div>
```

**Vendor card template** (repeat for each top vendor):

Slots per card:
- `«VENDOR_NAME»` — vendor display name
- `«VENDOR_AMOUNT»` — formatted total amount for this vendor
- `«FREQUENCY_LABEL»` — one of: "Monthly", "Weekly", "One-off", "Quarterly", "Irregular"
- `«FREQUENCY_COLOR»` — hex color for the frequency badge: `#16a34a` for Monthly/Weekly/Quarterly (recurring), `#64748b` for One-off, `#d97706` for Irregular
- `«FREQUENCY_BG»` — hex background for the frequency badge: `#f0fdf4` for recurring, `#f1f5f9` for One-off, `#fef3c7` for Irregular
- `«TREND_ICON»` — trend arrow character: `&#x25B2;` (up), `&#x25BC;` (down), `&#x25CF;` (flat/dot)
- `«TREND_COLOR»` — hex color: `#dc2626` for up (spending increasing), `#16a34a` for down (spending decreasing), `#64748b` for flat
- `«TREND_LABEL»` — e.g. "+12% vs last month", "-8% vs last month", "No change"
- `«TX_COUNT»` — number of transactions for this vendor in the period

```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #e2e8f0;border-radius:8px;background:#fff;"><div style="flex:1;min-width:0;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;"><span style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«VENDOR_NAME»</span><span style="font-size:10px;font-weight:500;color:«FREQUENCY_COLOR»;background:«FREQUENCY_BG»;padding:1px 6px;border-radius:4px;">«FREQUENCY_LABEL»</span></div><div style="font-size:11px;color:#64748b;">«VENDOR_AMOUNT» · «TX_COUNT» txns · <span style="color:«TREND_COLOR»;">«TREND_ICON» «TREND_LABEL»</span></div></div><button onclick="sendPrompt('Analyze vendor «VENDOR_NAME» — «VENDOR_AMOUNT» over «TX_COUNT» transactions')" style="padding:5px 12px;border-radius:6px;border:1px solid #c9a07a;background:#fdf6ee;color:#92400e;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Analyze</button></div>
```

Example with real data (for reference only — do not include this in output):
`«VENDOR_NAME»`->`AWS` `«VENDOR_AMOUNT»`->`GBP 1,200.00` `«FREQUENCY_LABEL»`->`Monthly` `«FREQUENCY_COLOR»`->`#16a34a` `«FREQUENCY_BG»`->`#f0fdf4` `«TREND_ICON»`->`&#x25B2;` `«TREND_COLOR»`->`#dc2626` `«TREND_LABEL»`->`+12% vs last month` `«TX_COUNT»`->`3`

## How to compute vendor data
1. Group all tasks by vendor name (case-insensitive match, trim whitespace).
2. For each vendor: sum amounts, count transactions, determine frequency pattern.
3. Sort vendors by total amount descending.
4. Take the top N (max 6) for both widgets.
5. `«TOTAL_VENDORS»` = count of ALL unique vendors (not just top N).
6. `«TOTAL_SPEND»` = sum of ALL vendor amounts (not just top N).
7. `«BAR_WIDTH_PCT»` = round(vendor_amount / max_vendor_amount * 100). The top vendor always gets 100.

## How to determine frequency
- 3+ transactions in the period from the same vendor -> "Monthly" (or "Weekly" if 8+ in a month)
- 2 transactions -> "Irregular"
- 1 transaction -> "One-off"
- Use quarterly if data spans multiple months and vendor appears once per month

## How to determine trend
- If prior-period data is available, compute percentage change: (current - previous) / previous * 100
- Up (increasing spend): `&#x25B2;` with `#dc2626`, label like "+12% vs last month"
- Down (decreasing spend): `&#x25BC;` with `#16a34a`, label like "-8% vs last month"
- Flat (no change or no prior data): `&#x25CF;` with `#64748b`, label "No change" or "New vendor"

## Behavioral notes
- Replace all «DATA_SLOTS» with real values from workspace_tasks. Never output the « » markers.
- Label constants are hardcoded in the templates — do not retype them outside the template.
- Use the business profile's currency for all amounts. Format with commas as thousands separators.
- If more than 6 vendors exist, show the top 6 and add a text line after Widget 1: "and N more vendors not shown — ask me to drill into any specific vendor."
- The "Analyze" button on each vendor card calls sendPrompt with the vendor name and amount so the user can drill deeper.
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
