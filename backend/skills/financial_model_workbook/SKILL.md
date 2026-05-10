# Financial Model Workbook Generator

## When to activate
- User requests creation or generation of a financial model workbook
- User wants to create a spreadsheet-based financial projection, budget, or analysis
- Request involves P&L, income statement, cash flow, or budget modeling in spreadsheet format
- User mentions generating or building financial models, workbooks, or spreadsheets

## Trigger phrases
- "Generate financial model"
- "Create financial workbook"
- "Build a financial model"
- "Generate financial spreadsheet"
- "Create financial projection"
- "Financial model excel"
- "Generate workbook"
- "P&L model"
- "Income statement model"
- "Cash flow model"
- "Budget model spreadsheet"
- "Financial forecast workbook"
- "Create a model"
- "Build projection"
- "Financial modeling"

## What you need to produce

When this skill activates, you must output a `tool_intents` JSON block to invoke the `generate_financial_model_workbook` capability. The JSON should be the ONLY content in your response.

### Tool Intent JSON Structure

```json
{
  "intent": "generate_financial_model_workbook",
  "parameters": {
    "model_type": "string - the type of financial model (e.g., 'pnl', 'cash_flow', 'budget', 'projection', 'dcf')",
    "time_period": "string - the time period covered (e.g., '2024', 'Q1 2024', '12 months')",
    "structure": "object - optional structure defining sheets, rows, or sections",
    "inputs": "object - optional key financial inputs or assumptions"
  }
}
```

### Parameter Guidelines

- **model_type**: Required. Common types include:
  - `pnl` or `income_statement` - Profit & Loss model
  - `cash_flow` - Cash flow projection
  - `budget` - Budget allocation model
  - `projection` - Financial projection/forecast
  - `dcf` - Discounted cash flow valuation
  - `custom` - Custom model structure

- **time_period**: Required. Specify the fiscal period (e.g., "FY2024", "Q1-Q4 2024", "24 months")

- **structure**: Optional. Define the workbook structure:
  - `sheets`: Array of sheet names
  - `sections`: Row categories or line items
  - `assumptions`: Input assumptions sheet

- **inputs**: Optional. Key financial assumptions:
  - `revenue`: Revenue assumptions
  - `costs`: Cost structure
  - `growth_rate`: Growth rate
  - `margins`: Margin assumptions

## Output format

Generate ONLY the raw JSON tool_intents block. Do NOT include prose, explanations, or markdown formatting around it.

Example valid response:
```json
{
  "intent": "generate_financial_model_workbook",
  "parameters": {
    "model_type": "pnl",
    "time_period": "FY2024",
    "structure": {
      "sheets": ["Summary", "Revenue", "Expenses", "Assumptions"],
      "sections": ["Revenue", "COGS", "Operating Expenses", "Net Income"]
    },
    "inputs": {
      "revenue_growth": 0.15,
      "gross_margin": 0.45,
      "opex_ratio": 0.30
    }
  }
}
```
