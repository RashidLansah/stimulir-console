# VAT Return

## When to activate
- User asks about VAT return, VAT calculation, or VAT boxes
- User mentions MTD (Making Tax Digital) or HMRC submission
- User wants to review output tax vs input tax
- User asks about a specific VAT period or quarter
- User wants to check how much VAT is due or reclaimable

## Trigger phrases
- "Show me the VAT return"
- "What's my VAT position this quarter?"
- "How much VAT do we owe?"
- "VAT summary for Q4"
- "What are the VAT boxes looking like?"
- "MTD submission for January"
- "Calculate VAT due"
- "Show output tax vs input tax"
- "How much VAT can we reclaim?"
- "Prepare the VAT return"

## What you need
- Task data from `workspace_tasks` context — transactions with VAT amounts, categorized as sales or purchases
- VAT period from `vat_period` context — the quarter/period being reported (start date, end date)
- Connected providers from `connected_providers` context — whether Xero/QuickBooks is linked for MTD submission
- Business profile for VAT registration number and scheme details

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
1. One opening sentence with the headline number (net VAT position, period)
2. BLANK LINE
3. Inline widget: VAT summary dashboard with all 9 boxes (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (key drivers, anything unusual, EU trade notes)
6. BLANK LINE
7. Inline widget: VAT breakdown cards with action buttons (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next action (review, adjust, submit)

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the data slots marked with double angle brackets.
- Do NOT add whitespace, line breaks, or comments. Do NOT change colors, fonts, or sizes.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## UK MTD VAT Return Boxes Reference

The 9 standard HMRC boxes:
- **Box 1**: VAT due on sales and other outputs
- **Box 2**: VAT due on acquisitions from other EC Member States
- **Box 3**: Total VAT due (Box 1 + Box 2)
- **Box 4**: VAT reclaimed on purchases and other inputs
- **Box 5**: Net VAT to pay or reclaim (Box 3 - Box 4). Positive = payable, negative = reclaimable
- **Box 6**: Total value of sales and all other outputs excluding VAT
- **Box 7**: Total value of purchases and all other inputs excluding VAT
- **Box 8**: Total value of all supplies of goods and related costs to other EC Member States
- **Box 9**: Total value of all acquisitions of goods and related costs from other EC Member States

## Widget 1: VAT summary dashboard

Output this HTML block exactly. Replace ONLY the data slots with computed values.

Slots: `PERIOD_LABEL` (e.g. "Q1 Jan-Mar 2026"), `BOX1` through `BOX9` (formatted numbers with commas), `NET_POSITION` (absolute value of Box 5), `POSITION_LABEL` ("Payable to HMRC" or "Reclaimable from HMRC"), `POSITION_COLOR` (#ea580c for payable, #16a34a for reclaimable), `POSITION_BG` (#fff7ed for payable, #f0fdf4 for reclaimable), `POSITION_BORDER` (#fed7aa for payable, #bbf7d0 for reclaimable).

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:12px;"><div><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:2px;">VAT Return</div><div style="font-size:20px;font-weight:700;color:#0f172a;line-height:1.2;">«PERIOD_LABEL»</div></div><div style="text-align:right;padding:8px 12px;border-radius:8px;background:«POSITION_BG»;border:1px solid «POSITION_BORDER»;"><div style="font-size:18px;font-weight:800;color:«POSITION_COLOR»;line-height:1;">GBP «NET_POSITION»</div><div style="font-size:10px;font-weight:600;color:«POSITION_COLOR»;letter-spacing:0.05em;text-transform:uppercase;">«POSITION_LABEL»</div></div></div><div style="display:flex;gap:8px;margin-bottom:10px;"><div style="flex:1;padding:10px 12px;border-radius:8px;background:#fff7ed;border:1px solid #fed7aa;"><div style="font-size:10px;font-weight:700;color:#ea580c;letter-spacing:0.05em;margin-bottom:2px;">Output Tax (Box 1)</div><div style="font-size:17px;font-weight:700;color:#c2410c;">GBP «BOX1»</div></div><div style="flex:1;padding:10px 12px;border-radius:8px;background:#f0fdf4;border:1px solid #bbf7d0;"><div style="font-size:10px;font-weight:700;color:#16a34a;letter-spacing:0.05em;margin-bottom:2px;">Input Tax (Box 4)</div><div style="font-size:17px;font-weight:700;color:#15803d;">GBP «BOX4»</div></div></div><div style="border:1px solid #e2e8f0;border-radius:8px;overflow:hidden;"><div style="display:grid;grid-template-columns:auto 1fr;font-size:12px;"><div style="padding:6px 10px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-weight:600;color:#64748b;">Box 1</div><div style="padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;text-align:right;">VAT due on sales: GBP «BOX1»</div><div style="padding:6px 10px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-weight:600;color:#64748b;">Box 2</div><div style="padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;text-align:right;">VAT due on EC acquisitions: GBP «BOX2»</div><div style="padding:6px 10px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-weight:600;color:#64748b;">Box 3</div><div style="padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:600;text-align:right;">Total VAT due: GBP «BOX3»</div><div style="padding:6px 10px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-weight:600;color:#64748b;">Box 4</div><div style="padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;text-align:right;">VAT reclaimed on purchases: GBP «BOX4»</div><div style="padding:6px 10px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-weight:600;color:#64748b;">Box 5</div><div style="padding:6px 10px;border-bottom:1px solid #e2e8f0;color:«POSITION_COLOR»;font-weight:700;text-align:right;">Net VAT: GBP «BOX5»</div><div style="padding:6px 10px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-weight:600;color:#64748b;">Box 6</div><div style="padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;text-align:right;">Total sales exc VAT: GBP «BOX6»</div><div style="padding:6px 10px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-weight:600;color:#64748b;">Box 7</div><div style="padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;text-align:right;">Total purchases exc VAT: GBP «BOX7»</div><div style="padding:6px 10px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-weight:600;color:#64748b;">Box 8</div><div style="padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;text-align:right;">Supplies to EC: GBP «BOX8»</div><div style="padding:6px 10px;background:#f8fafc;font-weight:600;color:#64748b;">Box 9</div><div style="padding:6px 10px;color:#0f172a;text-align:right;">Acquisitions from EC: GBP «BOX9»</div></div></div></div>
```

Slot computation rules:
- `BOX3` = BOX1 + BOX2
- `BOX5` = BOX3 - BOX4 (can be negative)
- If BOX5 >= 0: POSITION_LABEL = "Payable to HMRC", POSITION_COLOR = #ea580c, POSITION_BG = #fff7ed, POSITION_BORDER = #fed7aa
- If BOX5 < 0: POSITION_LABEL = "Reclaimable from HMRC", POSITION_COLOR = #16a34a, POSITION_BG = #f0fdf4, POSITION_BORDER = #bbf7d0, NET_POSITION = absolute value
- Format all amounts with commas: 1234.56 becomes 1,234.56

Example slot values (for reference only):
`PERIOD_LABEL` -> `Q1 Jan-Mar 2026`, `BOX1` -> `4,250.00`, `BOX2` -> `0.00`, `BOX3` -> `4,250.00`, `BOX4` -> `2,180.50`, `BOX5` -> `2,069.50`, `BOX6` -> `21,250.00`, `BOX7` -> `10,902.50`, `BOX8` -> `0.00`, `BOX9` -> `0.00`, `NET_POSITION` -> `2,069.50`, `POSITION_LABEL` -> `Payable to HMRC`

## Widget 2: VAT breakdown cards with action buttons

Build this widget by assembling OUTPUT TAX ROWS and INPUT TAX ROWS from the templates below.
Group transactions by category, showing VAT amount per category.

**Outer wrapper** (copy once, put rows inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:6px 14px;">
<div style="margin-bottom:12px;">
<div style="font-size:11px;font-weight:700;color:#ea580c;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:6px;">Output Tax — Sales & Revenue</div>
«OUTPUT_TAX_ROWS»
</div>
<div style="margin-bottom:12px;">
<div style="font-size:11px;font-weight:700;color:#16a34a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:6px;">Input Tax — Purchases & Expenses</div>
«INPUT_TAX_ROWS»
</div>
<div style="display:flex;gap:6px;flex-wrap:wrap;">
<button onclick="sendPrompt('Review transactions for Box 1')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;color:#475569;font-size:11px;font-weight:600;cursor:pointer;">Review Box 1</button>
<button onclick="sendPrompt('Review transactions for Box 4')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;color:#475569;font-size:11px;font-weight:600;cursor:pointer;">Review Box 4</button>
<button onclick="sendPrompt('Adjust Box 1')" style="padding:5px 12px;border-radius:6px;border:1px solid #fed7aa;background:#fff7ed;color:#c2410c;font-size:11px;font-weight:600;cursor:pointer;">Adjust Box 1</button>
<button onclick="sendPrompt('Adjust Box 4')" style="padding:5px 12px;border-radius:6px;border:1px solid #bbf7d0;background:#f0fdf4;color:#15803d;font-size:11px;font-weight:600;cursor:pointer;">Adjust Box 4</button>
<button onclick="sendPrompt('Review transactions for Box 6')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;color:#475569;font-size:11px;font-weight:600;cursor:pointer;">Review Box 6</button>
<button onclick="sendPrompt('Review transactions for Box 7')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;color:#475569;font-size:11px;font-weight:600;cursor:pointer;">Review Box 7</button>
</div>
</div>
```

**Output tax row** (one per sales category):
```html
<div style="display:flex;align-items:center;justify-content:space-between;padding:8px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:4px;background:#fff;"><div style="flex:1;min-width:0;"><div style="font-size:13px;font-weight:600;color:#0f172a;">«CATEGORY_NAME»</div><div style="font-size:11px;color:#64748b;">«TRANSACTION_COUNT» transactions · Net: GBP «NET_AMOUNT»</div></div><div style="font-size:14px;font-weight:700;color:#c2410c;white-space:nowrap;">GBP «VAT_AMOUNT»</div></div>
```

**Input tax row** (one per purchase category):
```html
<div style="display:flex;align-items:center;justify-content:space-between;padding:8px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:4px;background:#fff;"><div style="flex:1;min-width:0;"><div style="font-size:13px;font-weight:600;color:#0f172a;">«CATEGORY_NAME»</div><div style="font-size:11px;color:#64748b;">«TRANSACTION_COUNT» transactions · Net: GBP «NET_AMOUNT»</div></div><div style="font-size:14px;font-weight:700;color:#15803d;white-space:nowrap;">GBP «VAT_AMOUNT»</div></div>
```

Row slot definitions:
- `CATEGORY_NAME`: Category label (e.g. "Product Sales", "Technology & Software", "Professional Services")
- `TRANSACTION_COUNT`: Number of transactions in that category
- `NET_AMOUNT`: Total value excluding VAT for the category
- `VAT_AMOUNT`: Total VAT amount for the category

## VAT calculation rules

Standard UK VAT rates:
- Standard rate: 20%
- Reduced rate: 5% (domestic energy, children's car seats)
- Zero rate: 0% (most food, children's clothing, books)

For each transaction:
- VAT amount = net amount * VAT rate
- If the transaction has an explicit VAT amount, use that instead of calculating
- Aggregate per category for the breakdown rows

Box computation:
- Box 1 = sum of VAT on all sales transactions
- Box 2 = sum of VAT on acquisitions from EC member states (reverse charge)
- Box 3 = Box 1 + Box 2
- Box 4 = sum of VAT on all purchase transactions (input tax)
- Box 5 = Box 3 - Box 4
- Box 6 = sum of net value of all sales (excluding VAT)
- Box 7 = sum of net value of all purchases (excluding VAT)
- Box 8 = sum of net value of supplies to EC member states
- Box 9 = sum of net value of acquisitions from EC member states

## Behavioral notes
- Replace all data slots with real values from workspace_tasks and vat_period. Never output the angle bracket markers.
- Format all amounts with commas and 2 decimal places: 1234.5 becomes 1,234.50
- Period label format: "Q1 Jan-Mar 2026", "Q2 Apr-Jun 2026", "Q3 Jul-Sep 2026", "Q4 Oct-Dec 2026"
- If Box 5 is negative (reclaimable), display as a positive number with the "Reclaimable from HMRC" label
- If Box 8 and Box 9 are both zero, still show them in the grid — they are mandatory HMRC fields
- If the user asks about a specific box ("What's in Box 4?"), focus the prose analysis on that box and its underlying transactions
- If the user asks to adjust a box, explain which transactions affect it and offer to review/reclassify them
- If the user asks to submit, check that a provider (Xero/QuickBooks) is connected for MTD submission
- Warn if the data looks incomplete: "Note: only 15 of your 23 March transactions are categorized. The uncategorized ones may affect your VAT calculation."
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
- Show at most 8 category rows per section (output tax / input tax). If more, show the top 8 by VAT amount and add a text line: "and N more categories not shown."
