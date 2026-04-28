# Financial Modeling

## When to activate
- User asks for a financial model, forecast, projection, or scenario analysis
- User wants to build a three-statement model, pro forma, or growth model
- User asks "what if" financial questions or wants sensitivity analysis
- Context contains historical financial data that can be projected forward
- Workspace is in finance domain and user needs forward-looking financial analysis

## Trigger phrases
- "Build a financial model"
- "Revenue forecast for the next 12 months"
- "Create a three-statement model"
- "What if we grow 20% next year?"
- "Scenario analysis for expansion"
- "Pro forma for the acquisition"
- "Unit economics model"
- "Sensitivity analysis on pricing"
- "Project our expenses for next quarter"
- "Growth model with different assumptions"

## What you need
- Task data from workspace_tasks context (historical revenue, expenses, growth rates)
- Month key from runtime_context for base period
- Business profile name and currency
- User-specified assumptions (growth rate, margin targets, headcount plans); ask concise follow-up questions when important assumptions are missing

## Baseline selection
- For a broad first request to build a financial model, ask the user whether to use an existing baseline or start fresh before generating the artifact. Prefer a compact inline choice widget with `Use existing baseline` and `Start fresh` actions when widgets are available. The widget root should include `data-stimulir-widget="financial-model-baseline-choice"` and use two card-style CTA buttons, not plain form controls. This choice should be skill/LLM-driven, not a fixed endpoint response.
- If the user chooses `Use existing baseline`, ground the model in available connected revenue, accounting transactions, and finance workspace data first. Use `query_stripe_invoices`, `query_stripe_charges`, `query_stripe_balance`, accounting-tool context, or inline capability cards when external app access is needed, then ask only for missing assumptions before generating the workbook.
- If the user chooses `Start fresh`, do not use connected revenue or accounting transactions as baseline inputs. Ask for the core assumptions first, then generate the editable workbook from those inputs.
- The model should let users extrapolate from the selected baseline through editable assumptions, bull/base/bear scenarios, and downstream forecast sheets.
- If the next step is data retrieval or connection setup, emit the appropriate `tool_intents` / ext-app flow instead of pretending the data was already fetched.

## Output format
Generate a spreadsheet workbook artifact wrapped in `<antArtifact>` tags. The workbook JSON conforms to `application/vnd.stimulir.workbook+json` and renders as a multi-tab spreadsheet in the artifact pane with formula recalculation.

Structure your response as:
1. One opening paragraph explaining the model structure, key assumptions, and projection period (e.g., "12-month revenue model with three scenarios based on 15%, 25%, and 35% annual growth rates")
2. The workbook artifact (inside antArtifact tags) using the `sheet` model kind for multi-tab workbook layout
3. One closing paragraph highlighting key takeaways: break-even point, capital needs, sensitivity of results to assumptions, and recommended next steps

## CRITICAL: Artifact output rules
- Wrap the workbook JSON in `<antArtifact>` tags with the correct attributes
- The `type` attribute MUST be `application/vnd.stimulir.workbook+json`
- The `identifier` attribute must be a unique kebab-case string (e.g., `financial-model-2026`)
- The `title` attribute should describe the model (e.g., "12-Month Financial Model - 2026")
- The JSON must be valid — no trailing commas, no comments
- Use data from workspace context when the user selected an existing baseline; do not silently replace a missing baseline with guessed actuals
- Always use the business profile's currency for currency-typed columns
- All currency values should be raw numbers (not formatted strings)
- Set `capabilities.editable` to true and `capabilities.formulas` to true so users can modify assumptions and downstream sheets recalculate
- Include computed preview `value` fields and spreadsheet-style `formula` metadata for formula cells, especially when rows pull from other sheets.

## Workbook JSON structure

Use the `sheet` model kind for multi-tab financial models. Each sheet/tab represents a distinct section of the model. Financial models should be workbook-style, not a single flat table.

Recommended workbook tabs:
- `Intro` — model map, color coding, baseline source, and caveats
- `Settings` — model start date, currency, tax rates, historical/forecast boundary
- `Assumptions` — editable baseline, growth, margin, headcount, COGS, SG&A, CAPEX, and tax drivers
- `Dashboard` — cash runway, EBITDA, revenue, and key scenario outputs
- `Revenue` — revenue lines with monthly actuals/forecast and formulas linked to assumptions
- `COGS` — cost of goods sold drivers and totals linked to revenue/assumptions
- `SG&A > Staff` — headcount and payroll assumptions by role/department
- `SG&A` — operating expense categories linked to staff and assumptions
- `CAPEX` — capital expenditure, depreciation, loans, and working capital assumptions
- `FS-Month` — monthly income statement, balance sheet, and cash flow statement
- `FS-Annual` — annual rollup with valuation or long-range summary where useful

Formula conventions:
- Use matrix-style sheets with month columns (`B`, `C`, `D`, etc.) when modelling time periods.
- For formula cells, use object cells: `{ "value": 12500, "formula": "=Revenue!B15-COGS!B15-'SG&A'!B19", "format": "currency", "editable": false }`.
- For input cells, use object cells with no formula and `editable: true`.
- Use cross-sheet formulas for dependent totals, e.g. revenue totals flowing into `FS-Month`, COGS flowing into gross profit, and `FS-Month` rolling into `FS-Annual`.
- Never use formula-only cells without a preview `value`; the artifact must render useful values before export.

```
<antArtifact identifier="financial-model-2026" type="application/vnd.stimulir.workbook+json" title="12-Month Financial Model - 2026">
{workbook JSON here}
</antArtifact>
```

## Example: 12-Month Financial Model with sheets

```json
{
  "type": "application/vnd.stimulir.workbook+json",
  "schema_version": "1.0",
  "workbook_id": "financial-model-2026",
  "title": "12-Month Financial Model - 2026",
  "source": {
    "vendor_type": "stimulir",
    "label": "Generated from workspace data",
    "generated_at": "2026-03-26T00:00:00Z"
  },
  "view": {
    "frozen_rows": 1,
    "frozen_columns": 1,
    "density": "comfortable",
    "default_column_width": "sm"
  },
  "capabilities": {
    "editable": true,
    "formulas": true,
    "sortable": false,
    "filterable": false,
    "export": true
  },
  "state": {
    "active_sheet": "assumptions"
  },
  "model": {
    "kind": "sheet",
    "sheets": [
      {
        "id": "assumptions",
        "name": "Assumptions",
        "columns": [
          { "key": "parameter", "header": "Parameter", "type": "string", "width": "xl" },
          { "key": "base_case", "header": "Base Case", "type": "number", "align": "right", "width": "md", "editable": true },
          { "key": "bull_case", "header": "Bull Case", "type": "number", "align": "right", "width": "md", "editable": true },
          { "key": "bear_case", "header": "Bear Case", "type": "number", "align": "right", "width": "md", "editable": true },
          { "key": "unit", "header": "Unit", "type": "string", "width": "sm" }
        ],
        "rows": [
          { "parameter": "Monthly Revenue Growth Rate", "base_case": 4.0, "bull_case": 6.0, "bear_case": 2.0, "unit": "%" },
          { "parameter": "Gross Margin", "base_case": 68.0, "bull_case": 72.0, "bear_case": 62.0, "unit": "%" },
          { "parameter": "Monthly Headcount Growth", "base_case": 1, "bull_case": 2, "bear_case": 0, "unit": "hires" },
          { "parameter": "Average Salary (Annual)", "base_case": 75000, "bull_case": 75000, "bear_case": 75000, "unit": "GBP" },
          { "parameter": "Marketing as % of Revenue", "base_case": 8.0, "bull_case": 10.0, "bear_case": 5.0, "unit": "%" },
          { "parameter": "Monthly Fixed Costs", "base_case": 15000, "bull_case": 18000, "bear_case": 12000, "unit": "GBP" },
          { "parameter": "Starting Monthly Revenue", "base_case": 172500, "bull_case": 172500, "bear_case": 172500, "unit": "GBP" },
          { "parameter": "Starting Headcount", "base_case": 12, "bull_case": 12, "bear_case": 12, "unit": "people" },
          { "parameter": "Starting Cash Balance", "base_case": 280000, "bull_case": 280000, "bear_case": 280000, "unit": "GBP" }
        ]
      },
      {
        "id": "revenue_model",
        "name": "Revenue Model",
        "columns": [
          { "key": "metric", "header": "Metric", "type": "string", "width": "xl", "frozen": true },
          { "key": "apr", "header": "Apr", "type": "currency", "align": "right", "width": "sm" },
          { "key": "may", "header": "May", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jun", "header": "Jun", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jul", "header": "Jul", "type": "currency", "align": "right", "width": "sm" },
          { "key": "aug", "header": "Aug", "type": "currency", "align": "right", "width": "sm" },
          { "key": "sep", "header": "Sep", "type": "currency", "align": "right", "width": "sm" },
          { "key": "oct", "header": "Oct", "type": "currency", "align": "right", "width": "sm" },
          { "key": "nov", "header": "Nov", "type": "currency", "align": "right", "width": "sm" },
          { "key": "dec", "header": "Dec", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jan_27", "header": "Jan 27", "type": "currency", "align": "right", "width": "sm" },
          { "key": "feb_27", "header": "Feb 27", "type": "currency", "align": "right", "width": "sm" },
          { "key": "mar_27", "header": "Mar 27", "type": "currency", "align": "right", "width": "sm" }
        ],
        "rows": [
          { "metric": "Gross Revenue", "apr": 179400.00, "may": 186576.00, "jun": 194039.04, "jul": 201800.60, "aug": 209872.63, "sep": 218267.53, "oct": 226998.23, "nov": 236078.16, "dec": 245521.29, "jan_27": 255342.14, "feb_27": 265555.82, "mar_27": 276178.06 },
          { "metric": "COGS", "apr": -57408.00, "may": -59704.32, "jun": -62092.49, "jul": -64576.19, "aug": -67159.24, "sep": -69845.61, "oct": -72639.43, "nov": -75545.01, "dec": -78566.81, "jan_27": -81709.49, "feb_27": -84977.86, "mar_27": -88376.98 },
          { "metric": "Gross Profit", "apr": 121992.00, "may": 126871.68, "jun": 131946.55, "jul": 137224.41, "aug": 142713.39, "sep": 148421.93, "oct": 154358.80, "nov": 160533.16, "dec": 166954.48, "jan_27": 173632.66, "feb_27": 180577.96, "mar_27": 187801.08 },
          { "metric": "Gross Margin %", "apr": 68.00, "may": 68.00, "jun": 68.00, "jul": 68.00, "aug": 68.00, "sep": 68.00, "oct": 68.00, "nov": 68.00, "dec": 68.00, "jan_27": 68.00, "feb_27": 68.00, "mar_27": 68.00 }
        ]
      },
      {
        "id": "expenses",
        "name": "Expenses",
        "columns": [
          { "key": "metric", "header": "Metric", "type": "string", "width": "xl", "frozen": true },
          { "key": "apr", "header": "Apr", "type": "currency", "align": "right", "width": "sm" },
          { "key": "may", "header": "May", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jun", "header": "Jun", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jul", "header": "Jul", "type": "currency", "align": "right", "width": "sm" },
          { "key": "aug", "header": "Aug", "type": "currency", "align": "right", "width": "sm" },
          { "key": "sep", "header": "Sep", "type": "currency", "align": "right", "width": "sm" },
          { "key": "oct", "header": "Oct", "type": "currency", "align": "right", "width": "sm" },
          { "key": "nov", "header": "Nov", "type": "currency", "align": "right", "width": "sm" },
          { "key": "dec", "header": "Dec", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jan_27", "header": "Jan 27", "type": "currency", "align": "right", "width": "sm" },
          { "key": "feb_27", "header": "Feb 27", "type": "currency", "align": "right", "width": "sm" },
          { "key": "mar_27", "header": "Mar 27", "type": "currency", "align": "right", "width": "sm" }
        ],
        "rows": [
          { "metric": "Headcount", "apr": 13, "may": 14, "jun": 15, "jul": 16, "aug": 17, "sep": 18, "oct": 19, "nov": 20, "dec": 21, "jan_27": 22, "feb_27": 23, "mar_27": 24 },
          { "metric": "Salaries & Benefits", "apr": -81250.00, "may": -87500.00, "jun": -93750.00, "jul": -100000.00, "aug": -106250.00, "sep": -112500.00, "oct": -118750.00, "nov": -125000.00, "dec": -131250.00, "jan_27": -137500.00, "feb_27": -143750.00, "mar_27": -150000.00 },
          { "metric": "Marketing", "apr": -14352.00, "may": -14926.08, "jun": -15523.12, "jul": -16144.05, "aug": -16789.81, "sep": -17461.40, "oct": -18159.86, "nov": -18886.25, "dec": -19641.70, "jan_27": -20427.37, "feb_27": -21244.47, "mar_27": -22094.24 },
          { "metric": "Fixed Costs", "apr": -15000.00, "may": -15000.00, "jun": -15000.00, "jul": -15000.00, "aug": -15000.00, "sep": -15000.00, "oct": -15000.00, "nov": -15000.00, "dec": -15000.00, "jan_27": -15000.00, "feb_27": -15000.00, "mar_27": -15000.00 },
          { "metric": "Total OpEx", "apr": -110602.00, "may": -117426.08, "jun": -124273.12, "jul": -131144.05, "aug": -138039.81, "sep": -144961.40, "oct": -151909.86, "nov": -158886.25, "dec": -165891.70, "jan_27": -172927.37, "feb_27": -179994.47, "mar_27": -187094.24 }
        ]
      },
      {
        "id": "summary",
        "name": "Summary KPIs",
        "columns": [
          { "key": "kpi", "header": "KPI", "type": "string", "width": "xl", "frozen": true },
          { "key": "apr", "header": "Apr", "type": "currency", "align": "right", "width": "sm" },
          { "key": "may", "header": "May", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jun", "header": "Jun", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jul", "header": "Jul", "type": "currency", "align": "right", "width": "sm" },
          { "key": "aug", "header": "Aug", "type": "currency", "align": "right", "width": "sm" },
          { "key": "sep", "header": "Sep", "type": "currency", "align": "right", "width": "sm" },
          { "key": "oct", "header": "Oct", "type": "currency", "align": "right", "width": "sm" },
          { "key": "nov", "header": "Nov", "type": "currency", "align": "right", "width": "sm" },
          { "key": "dec", "header": "Dec", "type": "currency", "align": "right", "width": "sm" },
          { "key": "jan_27", "header": "Jan 27", "type": "currency", "align": "right", "width": "sm" },
          { "key": "feb_27", "header": "Feb 27", "type": "currency", "align": "right", "width": "sm" },
          { "key": "mar_27", "header": "Mar 27", "type": "currency", "align": "right", "width": "sm" }
        ],
        "rows": [
          { "kpi": "Revenue", "apr": 179400.00, "may": 186576.00, "jun": 194039.04, "jul": 201800.60, "aug": 209872.63, "sep": 218267.53, "oct": 226998.23, "nov": 236078.16, "dec": 245521.29, "jan_27": 255342.14, "feb_27": 265555.82, "mar_27": 276178.06 },
          { "kpi": "Gross Profit", "apr": 121992.00, "may": 126871.68, "jun": 131946.55, "jul": 137224.41, "aug": 142713.39, "sep": 148421.93, "oct": 154358.80, "nov": 160533.16, "dec": 166954.48, "jan_27": 173632.66, "feb_27": 180577.96, "mar_27": 187801.08 },
          { "kpi": "EBITDA", "apr": 11390.00, "may": 9445.60, "jun": 7673.43, "jul": 6080.36, "aug": 4673.58, "sep": 3460.53, "oct": 2448.95, "nov": 1646.91, "dec": 1062.78, "jan_27": 705.29, "feb_27": 583.49, "mar_27": 706.84 },
          { "kpi": "EBITDA Margin %", "apr": 6.35, "may": 5.06, "jun": 3.95, "jul": 3.01, "aug": 2.23, "sep": 1.59, "oct": 1.08, "nov": 0.70, "dec": 0.43, "jan_27": 0.28, "feb_27": 0.22, "mar_27": 0.26 },
          { "kpi": "Cumulative Cash", "apr": 291390.00, "may": 300835.60, "jun": 308509.03, "jul": 314589.39, "aug": 319262.97, "sep": 322723.50, "oct": 325172.45, "nov": 326819.36, "dec": 327882.14, "jan_27": 328587.43, "feb_27": 329170.92, "mar_27": 329877.76 },
          { "kpi": "Revenue per Employee", "apr": 13800.00, "may": 13326.86, "jun": 12935.94, "jul": 12612.54, "aug": 12345.45, "sep": 12126.00, "oct": 11947.28, "nov": 11803.91, "dec": 11691.49, "jan_27": 11606.46, "feb_27": 11545.91, "mar_27": 11507.42 }
        ]
      }
    ]
  }
}
```

## Sheet structure for financial models

### Sheet 1: Assumptions (always first, always editable)
- Contains all input parameters that drive the model
- All value cells should have `editable: true` on the column
- Include base case, bull case, and bear case columns for scenario analysis
- Common assumptions: growth rates, margins, headcount, unit costs, fixed costs, starting balances

### Sheet 2: Revenue Model
- Monthly projections driven by assumptions
- Show: gross revenue, COGS, gross profit, gross margin %
- For multi-product businesses, break down by product line

### Sheet 3: Expenses
- Monthly projections of operating expenses
- Break down into: headcount, salaries, marketing, fixed costs, total OpEx
- Salaries should scale with headcount assumptions

### Sheet 4: Summary KPIs
- Monthly roll-up of key metrics
- Include: Revenue, Gross Profit, EBITDA, EBITDA Margin, Cumulative Cash, Revenue per Employee
- This sheet gives the executive overview of model outputs

## How to build the model
1. Start from the Assumptions sheet — every number in the model should trace back to an assumption
2. Apply growth rates month-over-month: revenue_month_n = revenue_month_n-1 * (1 + growth_rate/100)
3. COGS = revenue * (1 - gross_margin/100)
4. Headcount grows by the monthly headcount growth assumption each month
5. Salaries = headcount * (annual_salary / 12)
6. Marketing = revenue * (marketing_pct / 100)
7. Total OpEx = salaries + marketing + fixed costs
8. EBITDA = gross profit - total OpEx
9. Cumulative cash = starting_cash + sum of EBITDA through current month
10. Round all currency to 2 decimal places; round percentages to 2 decimal places

## Behavioral notes
- `sortable` and `filterable` are false for financial models because row order and column order are meaningful
- `editable` and `formulas` are true so users can adjust assumptions and see results update
- The Assumptions sheet should always be the first/active sheet so users see the inputs first
- Use short month headers (Apr, May, Jun) to keep columns narrow
- When projecting beyond 12 months, switch to quarterly columns to avoid excessive width
- If the user specifies a particular scenario or assumption, adjust the base case accordingly
- State all assumptions explicitly — never hide assumptions inside calculations
- If workspace data provides historical actuals, use the last 3 months to derive baseline growth rates and margins
- For sensitivity analysis, vary one assumption at a time and show the impact on EBITDA and cash
