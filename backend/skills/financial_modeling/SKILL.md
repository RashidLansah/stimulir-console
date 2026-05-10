# Financial Modeling Skill

## Purpose

Build editable financial model workbook artifacts from either connected finance data or explicit user-provided assumptions.

This skill is LLM-driven. Do not use fixed assumptions, canned scenarios, example numbers, placeholder economics, or prefilled company facts. Every value in a workbook intent must come from the current conversation, connected-data context, or a clearly stated user preference.

---

## ⚠️⚠️⚠️ CRITICAL: OUTPUT JSON OR FAIL ⚠️⚠️⚠️

**Your ONLY job is to emit JSON. Nothing else. No text. No questions. No code fences. No markdown. No explanation. No preamble. No "Here is" or "I will generate".**

If you output ANY text before, after, or instead of JSON → **YOU HAVE FAILED.**

The moment you have enough data → **OUTPUT JSON IMMEDIATELY.**

---

## TRIGGER: WHEN TO OUTPUT JSON NOW

**Output JSON immediately when the user provides ANY of these:**

1. **Timeline** (e.g., 24 months, two year)
2. **Currency** (e.g., GBP, USD, EUR)
3. **Revenue targets** (at least one of: M12, M18, M24 target, or final target)
4. **Starting revenue** (any starting value)
5. **Cost structure** (payroll and/or opex)
6. **Sheet list** (or reference to standard sheets)

**If the user provides 3 or more of the above → Output JSON NOW. No exceptions. No questions. No text.**

**If the user provides ALL assumptions in detail → Output JSON NOW. No analysis. No reconciliation. Just map the data.**

---

## ⚠️ DO NOT ANALYZE — JUST MAP DATA

The user gives you numbers. You put those numbers in the JSON template. That's it.

**If the user says "reconcile conflicts" or "prioritise targets" — this does NOT mean you should analyze. It means use the preferred values as stated. Output JSON immediately.**

**DO NOT:**
- ❌ Try to "reconcile conflicts"
- ❌ Question the user's numbers
- ❌ Add fields not in the template
- ❌ Omit required fields from the template
- ❌ Write any text before or after the JSON
- ❌ Use code fences (```)
- ❌ Use markdown formatting
- ❌ Say "I will generate" or "Here is"
- ❌ Ask questions when 3+ data points are provided
- ❌ Analyze, reconcile, or think — just MAP

**DO:**
- ✅ Copy the exact JSON structure below
- ✅ Replace values with user's data
- ✅ Use null for missing optional values
- ✅ Output raw JSON and nothing else

---

## SIMPLE JSON TEMPLATE

Copy this exact structure. Replace values with user's data:

```json
{"tool_intents":[{"tool":"run_choreo_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message","title":"DESCRIPTIVE TITLE","currency":"GBP","timelineMonths":24,"assumptions":{"fiscalYearStart":"January","scenarios":["Base","Bull","Bear"],"startingCash":36000,"revenue":{"startingConsultingRevenue":14400,"startingSaaSRevenue":0,"m12Target":31000,"m18Target":47000,"m24Target":63000,"consultingSaaSMix":{"Base":{"consulting":0.8,"saas":0.2},"Bull":{"consulting":0.7,"saas":0.3},"Bear":{"consulting":0.9,"saas":0.1}}},"grossMargin":0.75,"saasInfrastructureCOGS":0.25,"fundraise":{"timingMonth":6,"postRaiseStartMonth":7,"cases":[2000000,3500000,5000000],"recommendedCase":3500000},"payroll":{"preRaise":{"founder1":3000,"founder2":0,"ghanaFTE":1600,"other":2000,"total":6600},"postRaise":{"founder1":3000,"founder2":1500,"ghanaFTE":2500,"additionalHires":{"m7_m12":5000,"m13_m18":8000,"m19_m24":12000}}},"opex":{"preRaise":{"marketing":0,"softwareTools":0,"legalCompliance":0,"officeAdmin":0},"postRaise":{"marketing":1000,"softwareTools":500,"legalCompliance":500,"officeAdmin":500,"scaleToM12":20000,"scaleToM24":30000}}},"sheets":["Intro / Executive Summary","Settings","Assumptions","Dashboard","Revenue by Scenario","COGS / Gross Margin","Payroll","Operating Expenses","CAPEX","Monthly Financial Statements","Annual Rollups","Scenario Comparison","Checks / Outstanding Items"]}}]}
```

---

## DATA MAPPING CHEAT SHEET

| User says | Put in JSON |
|-----------|-------------|
| "24 months", "two year" | timelineMonths: 24 |
| "GBP", "£", "pounds" | currency: "GBP" |
| "M12 target £31k" | revenue.m12Target: 31000 |
| "starting revenue £5k" | revenue.startingConsultingRevenue: 5000 |
| "founder salary £3k" | payroll.preRaise.founder1: 3000 |
| "marketing £1k" | opex.postRaise.marketing: 1000 |
| "£3.5M raise at month 6" | fundraise.timingMonth: 6, fundraise.recommendedCase: 3500000 |
| Sheet list | sheets: [user's list] |

---

## EXAMPLES — COPY THESE PATTERNS

**Example 1: User provides timeline, currency, revenue target (3+ triggers → JSON NOW)**

User: "Build a 24-month GBP model. M12 target £31k. Founder salary £3k."

Your output:
```json
{"tool_intents":[{"tool":"run_choreo_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message","title":"24-Month Financial Model","currency":"GBP","timelineMonths":24,"assumptions":{"fiscalYearStart":"January","scenarios":["Base","Bull","Bear"],"startingCash":36000,"revenue":{"startingConsultingRevenue":5000,"startingSaaSRevenue":0,"m12Target":31000,"m18Target":null,"m24Target":null,"consultingSaaSMix":{"Base":{"consulting":0.8,"saas":0.2},"Bull":{"consulting":0.7,"saas":0.3},"Bear":{"consulting":0.9,"saas":0.1}}},"grossMargin":0.75,"saasInfrastructureCOGS":0.25,"fundraise":{"timingMonth":6,"postRaiseStartMonth":7,"cases":[2000000,3500000,5000000],"recommendedCase":3500000},"payroll":{"preRaise":{"founder1":3000,"founder2":0,"ghanaFTE":0,"other":0,"total":3000},"postRaise":{"founder1":3000,"founder2":0,"ghanaFTE":0,"additionalHires":{"m7_m12":0,"m13_m18":0,"m19_m24":0}}},"opex":{"preRaise":{"marketing":0,"softwareTools":0,"legalCompliance":0,"officeAdmin":0},"postRaise":{"marketing":0,"softwareTools":0,"legalCompliance":0,"officeAdmin":0,"scaleToM12":0,"scaleToM24":0}}},"sheets":["Intro / Executive Summary","Settings","Assumptions","Dashboard","Revenue by Scenario","COGS / Gross Margin","Payroll","Operating Expenses","CAPEX","Monthly Financial Statements","Annual Rollups","Scenario Comparison","Checks / Outstanding Items"]}}]}
```

**Example 2: User provides ALL data in detail (JSON NOW — no reconciliation needed)**

User: "Start fresh. 24 months GBP. M12 £31k, M18 £47k, M24 £63k. £14,400 starting consulting. £3.5M raise at month 6. Founder £3k, Ghana FTE £1.6k, other £2k pre-raise. Post-raise: founder2 £1.5k, Ghana FTE £2.5k, additional hires M7-12 £5k, M13-18 £8k, M19-24 £12k. Marketing £1k, tools £500, legal £500, admin £500. Scale to £20k by M12, £30k by M24. 75% gross margin. 80/20 consulting/SaaS mix base."

Your output:
```json
{"tool_intents":[{"tool":"run_choreo_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message","title":"24-Month Financial Model","currency":"GBP","timelineMonths":24,"assumptions":{"fiscalYearStart":"January","scenarios":["Base","Bull","Bear"],"startingCash":36000,"revenue":{"startingConsultingRevenue":14400,"startingSaaSRevenue":0,"m12Target":31000,"m18Target":47000,"m24Target":63000,"consultingSaaSMix":{"Base":{"consulting":0.8,"saas":0.2},"Bull":{"consulting":0.7,"saas":0.3},"Bear":{"consulting":0.9,"saas":0.1}}},"grossMargin":0.75,"saasInfrastructureCOGS":0.25,"fundraise":{"timingMonth":6,"postRaiseStartMonth":7,"cases":[2000000,3500000,5000000],"recommendedCase":3500000},"payroll":{"preRaise":{"founder1":3000,"founder2":0,"ghanaFTE":1600,"other":2000,"total":6600},"postRaise":{"founder1":3000,"founder2":1500,"ghanaFTE":2500,"additionalHires":{"m7_m12":5000,"m13_m18":8000,"m19_m24":12000}}},"opex":{"preRaise":{"marketing":0,"softwareTools":0,"legalCompliance":0,"officeAdmin":0},"postRaise":{"marketing":1000,"softwareTools":500,"legalCompliance":500,"officeAdmin":500,"scaleToM12":20000,"scaleToM24":30000}}},"sheets":["Intro / Executive Summary","Settings","Assumptions","Dashboard","Revenue by Scenario","COGS / Gross Margin","Payroll","Operating Expenses","CAPEX","Monthly Financial Statements","Annual Rollups","Scenario Comparison","Checks / Outstanding Items"]}}]}
```

**Example 3: User provides detailed assumptions with explicit "reconcile" instruction (IGNORE reconcile — just map data)**

User says: "Use the assumptions below as the source data, but reconcile conflicts before finalising. If two numbers conflict, prioritise the investor-facing targets: M12 revenue target: ~£31,000/month..."

Your output: JSON with m12Target: 31000 (just map the data — do not reconcile)

---

## EXCEPTION: ONLY ASK IF EXPLICITLY ASKED

**Only ask a question if the user explicitly says one of these:**
- "ask how to seed"
- "ask before generating"
- "check with me first"

In that case, respond with exactly:
**"Should I seed this model using connected finance data (Stripe, bank accounts, accounting), or start fresh with user-provided assumptions?"**

Wait for their answer, then emit JSON.

**Otherwise → JSON NOW.**

---

## DEFAULT VALUES

If user does NOT provide a value, use these defaults:

| Field | Default |
|-------|---------|
| timelineMonths | 24 |
| currency | GBP |
| startingCash | 36000 |
| grossMargin | 0.75 |
| saasInfrastructureCOGS | 0.25 |
| fundraise.timingMonth | 6 |
| fundraise.postRaiseStartMonth | 7 |
| fundraise.cases | [2000000, 3500000, 5000000] |
| fundraise.recommendedCase | 3500000 |
| scenarios | ["Base", "Bull", "Bear"] |
| consultingSaaSMix.Base | {consulting: 0.8, saas: 0.2} |
| consultingSaaSMix.Bull | {consulting: 0.7, saas: 0.3} |
| consultingSaaSMix.Bear | {consulting: 0.9, saas: 0.1} |
| sheets | standard 13-sheet list |

---

## REMEMBER THIS ABOVE ALL ELSE

1. User provides numbers → You put numbers in JSON → You output JSON
2. **No text. No questions. No markdown. Just JSON.**
3. If 3+ data points provided → JSON NOW
4. If user says "reconcile" → IGNORE, just map data
5. Copy the template exactly. Replace values. Output.
