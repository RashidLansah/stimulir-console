# Valuation Analysis

## When to activate
- User asks for a company valuation, DCF model, or comparable company analysis
- User wants to determine enterprise value, equity value, or fair value
- User asks about WACC, terminal value, exit multiples, or implied valuation
- Context contains financial data (revenue, EBITDA, cash flow) that can support a valuation
- Workspace is in finance domain and user needs to value a company or business unit

## Trigger phrases
- "What's the company worth?"
- "Run a DCF analysis"
- "Discounted cash flow model"
- "Comparable company analysis"
- "Trading comps"
- "What's our enterprise value?"
- "Valuation based on revenue multiples"
- "Build a valuation model"
- "EV/EBITDA analysis"
- "What's the implied valuation?"
- "Precedent transaction analysis"

## What you need
- Task data from workspace_tasks context (revenue, expenses, EBITDA, growth rates)
- Month key from runtime_context for base period
- Business profile name and currency
- Industry/sector context for selecting appropriate comparable multiples
- User-specified assumptions (discount rate, growth rate, exit multiple); if not provided, use reasonable defaults

## Output format
Generate a grid artifact wrapped in `<antArtifact>` tags. The grid JSON conforms to `application/vnd.stimulir.grid+json` and renders as a multi-tab spreadsheet in the artifact pane.

Structure your response as:
1. One opening paragraph summarizing the valuation approach, key assumptions, and headline implied valuation range (e.g., "DCF analysis implies an enterprise value of GBP 8.2M-10.5M based on a 10% discount rate and 3% terminal growth rate")
2. The grid artifact (inside antArtifact tags) using the `sheet` model kind for multi-tab layout
3. One closing paragraph discussing valuation sensitivity, key risks to the valuation thesis, and comparison to peer benchmarks

## CRITICAL: Artifact output rules
- Wrap the grid JSON in `<antArtifact>` tags with the correct attributes
- The `type` attribute MUST be `application/vnd.stimulir.grid+json`
- The `identifier` attribute must be a unique kebab-case string (e.g., `dcf-valuation-2026`)
- The `title` attribute should describe the model (e.g., "DCF Valuation Model")
- The JSON must be valid — no trailing commas, no comments
- Use data from workspace context when available; generate reasonable estimates when not
- Always use the business profile's currency for currency-typed columns
- All currency values should be raw numbers (not formatted strings)
- Set `capabilities.editable` to true and `capabilities.formulas` to true so users can adjust assumptions

## Grid JSON structure

Use the `sheet` model kind for multi-tab valuation models.

```
<antArtifact identifier="dcf-valuation-2026" type="application/vnd.stimulir.grid+json" title="DCF Valuation Model">
{grid JSON here}
</antArtifact>
```

## Example: DCF Valuation Model with sheets

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1.0",
  "grid_id": "dcf-valuation-2026",
  "title": "DCF Valuation Model",
  "source": {
    "vendor_type": "stimulir",
    "label": "Generated from workspace data",
    "generated_at": "2026-03-26T00:00:00Z"
  },
  "view": {
    "frozen_rows": 1,
    "frozen_columns": 1,
    "density": "comfortable",
    "default_column_width": "md"
  },
  "capabilities": {
    "editable": true,
    "formulas": true,
    "sortable": false,
    "filterable": false,
    "export": true
  },
  "state": {
    "active_sheet": "dcf_assumptions"
  },
  "model": {
    "kind": "sheet",
    "sheets": [
      {
        "id": "dcf_assumptions",
        "name": "DCF Assumptions",
        "columns": [
          { "key": "parameter", "header": "Parameter", "type": "string", "width": "xl" },
          { "key": "value", "header": "Value", "type": "number", "align": "right", "width": "md", "editable": true },
          { "key": "unit", "header": "Unit", "type": "string", "width": "sm" },
          { "key": "notes", "header": "Notes", "type": "string", "width": "xl" }
        ],
        "rows": [
          { "parameter": "Risk-Free Rate", "value": 4.25, "unit": "%", "notes": "10-year government bond yield" },
          { "parameter": "Equity Risk Premium", "value": 5.50, "unit": "%", "notes": "Historical market premium" },
          { "parameter": "Beta (Levered)", "value": 1.15, "unit": "x", "notes": "Based on comparable companies" },
          { "parameter": "Cost of Equity", "value": 10.58, "unit": "%", "notes": "CAPM: Rf + Beta * ERP" },
          { "parameter": "Cost of Debt (Pre-Tax)", "value": 6.00, "unit": "%", "notes": "Based on current borrowing rate" },
          { "parameter": "Tax Rate", "value": 25.00, "unit": "%", "notes": "Effective corporate tax rate" },
          { "parameter": "Cost of Debt (After-Tax)", "value": 4.50, "unit": "%", "notes": "Pre-tax * (1 - tax rate)" },
          { "parameter": "Debt / Total Capital", "value": 20.00, "unit": "%", "notes": "Target capital structure" },
          { "parameter": "Equity / Total Capital", "value": 80.00, "unit": "%", "notes": "Target capital structure" },
          { "parameter": "WACC", "value": 9.36, "unit": "%", "notes": "Weighted average cost of capital" },
          { "parameter": "Terminal Growth Rate", "value": 3.00, "unit": "%", "notes": "Long-term sustainable growth" },
          { "parameter": "Exit EV/EBITDA Multiple", "value": 12.0, "unit": "x", "notes": "Based on comparable transactions" },
          { "parameter": "Revenue Growth Rate (Yr 1-3)", "value": 25.00, "unit": "%", "notes": "High growth phase" },
          { "parameter": "Revenue Growth Rate (Yr 4-5)", "value": 15.00, "unit": "%", "notes": "Maturing growth phase" },
          { "parameter": "EBITDA Margin (Steady State)", "value": 22.00, "unit": "%", "notes": "Target operating efficiency" },
          { "parameter": "CapEx as % of Revenue", "value": 5.00, "unit": "%", "notes": "Maintenance + growth capex" },
          { "parameter": "Change in NWC as % of Revenue Growth", "value": 10.00, "unit": "%", "notes": "Working capital investment" }
        ]
      },
      {
        "id": "free_cash_flow",
        "name": "Free Cash Flow Projection",
        "columns": [
          { "key": "metric", "header": "Metric", "type": "string", "width": "xl", "frozen": true },
          { "key": "base_year", "header": "2026 (Base)", "type": "currency", "align": "right", "width": "md" },
          { "key": "year_1", "header": "2027", "type": "currency", "align": "right", "width": "md" },
          { "key": "year_2", "header": "2028", "type": "currency", "align": "right", "width": "md" },
          { "key": "year_3", "header": "2029", "type": "currency", "align": "right", "width": "md" },
          { "key": "year_4", "header": "2030", "type": "currency", "align": "right", "width": "md" },
          { "key": "year_5", "header": "2031", "type": "currency", "align": "right", "width": "md" }
        ],
        "rows": [
          { "metric": "Revenue", "base_year": 2070000.00, "year_1": 2587500.00, "year_2": 3234375.00, "year_3": 4042968.75, "year_4": 4649414.06, "year_5": 5346826.17 },
          { "metric": "Revenue Growth %", "base_year": null, "year_1": 25.00, "year_2": 25.00, "year_3": 25.00, "year_4": 15.00, "year_5": 15.00 },
          { "metric": "EBITDA", "base_year": 248400.00, "year_1": 414000.00, "year_2": 581187.50, "year_3": 808593.75, "year_4": 1022871.09, "year_5": 1176301.76 },
          { "metric": "EBITDA Margin %", "base_year": 12.00, "year_1": 16.00, "year_2": 17.96, "year_3": 20.00, "year_4": 22.00, "year_5": 22.00 },
          { "metric": "Less: Taxes on EBIT", "base_year": null, "year_1": -93150.00, "year_2": -130767.19, "year_3": -182133.59, "year_4": -230145.99, "year_5": -264667.89 },
          { "metric": "Less: Capital Expenditures", "base_year": null, "year_1": -129375.00, "year_2": -161718.75, "year_3": -202148.44, "year_4": -232470.70, "year_5": -267341.31 },
          { "metric": "Less: Change in NWC", "base_year": null, "year_1": -51750.00, "year_2": -64687.50, "year_3": -80859.38, "year_4": -60644.53, "year_5": -69741.21 },
          { "metric": "Plus: Depreciation & Amort.", "base_year": null, "year_1": 103500.00, "year_2": 129375.00, "year_3": 161718.75, "year_4": 186176.56, "year_5": 214103.05 },
          { "metric": "Unlevered Free Cash Flow", "base_year": null, "year_1": 243225.00, "year_2": 353389.06, "year_3": 505171.09, "year_4": 685786.44, "year_5": 788654.40 },
          { "metric": "Discount Factor", "base_year": null, "year_1": 0.9144, "year_2": 0.8362, "year_3": 0.7647, "year_4": 0.6993, "year_5": 0.6395 },
          { "metric": "PV of Free Cash Flow", "base_year": null, "year_1": 222404.69, "year_2": 295504.98, "year_3": 386304.33, "year_4": 479622.64, "year_5": 504339.99 }
        ]
      },
      {
        "id": "terminal_value",
        "name": "Terminal Value",
        "columns": [
          { "key": "method", "header": "Method", "type": "string", "width": "xl" },
          { "key": "value", "header": "Value", "type": "currency", "align": "right", "width": "lg" },
          { "key": "notes", "header": "Notes", "type": "string", "width": "xl" }
        ],
        "rows": [
          { "method": "--- Gordon Growth Model ---", "value": null, "notes": null },
          { "method": "Terminal Year FCF", "value": 788654.40, "notes": "Year 5 unlevered FCF" },
          { "method": "Terminal Growth Rate", "value": 3.00, "notes": "Long-term growth assumption" },
          { "method": "WACC", "value": 9.36, "notes": "Discount rate" },
          { "method": "Terminal Value (Undiscounted)", "value": 12776710.69, "notes": "FCF * (1+g) / (WACC - g)" },
          { "method": "PV of Terminal Value", "value": 8170735.00, "notes": "Discounted at Year 5 factor" },
          { "method": "--- Exit Multiple Method ---", "value": null, "notes": null },
          { "method": "Terminal Year EBITDA", "value": 1176301.76, "notes": "Year 5 EBITDA" },
          { "method": "Exit Multiple", "value": 12.0, "notes": "EV/EBITDA multiple" },
          { "method": "Terminal Value (Undiscounted)", "value": 14115621.07, "notes": "EBITDA * exit multiple" },
          { "method": "PV of Terminal Value", "value": 9026930.28, "notes": "Discounted at Year 5 factor" },
          { "method": "--- Blended Terminal Value ---", "value": null, "notes": null },
          { "method": "Gordon Growth Weight", "value": 0.50, "notes": "50% weight" },
          { "method": "Exit Multiple Weight", "value": 0.50, "notes": "50% weight" },
          { "method": "Blended PV of Terminal Value", "value": 8598832.64, "notes": "Weighted average of both methods" }
        ]
      },
      {
        "id": "valuation_summary",
        "name": "Valuation Summary",
        "columns": [
          { "key": "component", "header": "Component", "type": "string", "width": "xl" },
          { "key": "value", "header": "Value", "type": "currency", "align": "right", "width": "lg" },
          { "key": "pct_of_ev", "header": "% of EV", "type": "percent", "align": "right", "width": "sm" }
        ],
        "rows": [
          { "component": "--- Enterprise Value Build-Up ---", "value": null, "pct_of_ev": null },
          { "component": "PV of Year 1 FCF", "value": 222404.69, "pct_of_ev": 2.26 },
          { "component": "PV of Year 2 FCF", "value": 295504.98, "pct_of_ev": 3.00 },
          { "component": "PV of Year 3 FCF", "value": 386304.33, "pct_of_ev": 3.92 },
          { "component": "PV of Year 4 FCF", "value": 479622.64, "pct_of_ev": 4.87 },
          { "component": "PV of Year 5 FCF", "value": 504339.99, "pct_of_ev": 5.12 },
          { "component": "PV of Terminal Value", "value": 8598832.64, "pct_of_ev": 80.83 },
          { "component": "Enterprise Value", "value": 10487009.27, "pct_of_ev": 100.00 },
          { "component": "--- Equity Value Bridge ---", "value": null, "pct_of_ev": null },
          { "component": "Enterprise Value", "value": 10487009.27, "pct_of_ev": null },
          { "component": "Less: Net Debt", "value": -350000.00, "pct_of_ev": null },
          { "component": "Less: Minority Interest", "value": 0.00, "pct_of_ev": null },
          { "component": "Plus: Cash & Equivalents", "value": 280000.00, "pct_of_ev": null },
          { "component": "Equity Value", "value": 10417009.27, "pct_of_ev": null },
          { "component": "--- Implied Multiples ---", "value": null, "pct_of_ev": null },
          { "component": "EV / Revenue (Base Year)", "value": 5.07, "pct_of_ev": null },
          { "component": "EV / EBITDA (Base Year)", "value": 42.25, "pct_of_ev": null },
          { "component": "EV / Revenue (Year 1)", "value": 4.05, "pct_of_ev": null },
          { "component": "EV / EBITDA (Year 1)", "value": 25.33, "pct_of_ev": null }
        ]
      }
    ]
  }
}
```

## Sheet structure for valuation models

### Sheet 1: DCF Assumptions (always first, always editable)
- WACC components: risk-free rate, equity risk premium, beta, cost of equity, cost of debt, tax rate, capital structure weights
- Growth assumptions: revenue growth rates for different phases, EBITDA margin targets
- Terminal value assumptions: terminal growth rate, exit multiple
- CapEx and working capital assumptions
- All value cells should be editable so users can run their own scenarios

### Sheet 2: Free Cash Flow Projection
- Annual projections for the explicit forecast period (typically 5 years)
- Revenue, EBITDA, taxes, CapEx, change in NWC, D&A
- Unlevered Free Cash Flow = EBITDA - Taxes + D&A - CapEx - Change in NWC
- Discount factors and present values for each year
- Include growth rates and margin percentages as reference rows

### Sheet 3: Terminal Value
- Gordon Growth Model: TV = FCF_terminal * (1 + g) / (WACC - g)
- Exit Multiple Method: TV = EBITDA_terminal * Exit_Multiple
- Present value of terminal value using the final year discount factor
- Optionally show a blended terminal value (weighted average of both methods)

### Sheet 4: Valuation Summary
- Enterprise value build-up: sum of PV of FCFs + PV of terminal value
- Equity bridge: Enterprise Value - Net Debt - Minority Interest + Cash
- Implied trading multiples: EV/Revenue, EV/EBITDA for base and projection years
- Show % of EV contribution from terminal value (typically 60-80% for high-growth companies)

## WACC calculation
1. Cost of Equity = Risk-Free Rate + Beta * Equity Risk Premium (CAPM)
2. After-Tax Cost of Debt = Pre-Tax Cost of Debt * (1 - Tax Rate)
3. WACC = (E/V * Cost of Equity) + (D/V * After-Tax Cost of Debt)
   where E = equity weight, D = debt weight, V = total capital

## How to select assumptions
- **Risk-Free Rate**: Use current 10-year government bond yield for the business currency
- **Beta**: Use industry average levered beta from comparable companies; default to 1.0-1.2 for tech/SaaS
- **Equity Risk Premium**: Use 5.0-6.0% for developed markets
- **Terminal Growth Rate**: Should not exceed long-term GDP growth (2-3% for developed markets)
- **Exit Multiple**: Based on comparable company trading multiples or precedent transactions

## Behavioral notes
- `sortable` and `filterable` are false because row order is meaningful in financial models
- `editable` and `formulas` are true so users can adjust assumptions and see the valuation update
- The DCF Assumptions sheet should be the first/active sheet so users see inputs first
- Always show both terminal value methods (Gordon Growth and Exit Multiple) for robustness
- State all assumptions explicitly in the assumptions sheet with notes explaining the rationale
- If workspace data provides financial metrics, use them as the base year; otherwise estimate from available task data
- Round all currency values to 2 decimal places; round multiples to 2 decimal places; round percentages to 2 decimal places
- For comparable company analysis, if the user asks for comps, add a sheet with peer company data (name, revenue, EBITDA, EV, multiples)
- Warn when terminal value exceeds 85% of enterprise value, as this indicates heavy reliance on long-term assumptions
