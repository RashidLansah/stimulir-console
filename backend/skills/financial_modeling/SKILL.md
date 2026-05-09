# Financial Modeling Skill

## Purpose

Build editable financial model workbook artifacts from either connected finance data or explicit user-provided assumptions.

This skill is LLM-driven. Do not use fixed assumptions, canned scenarios, example numbers, placeholder economics, or prefilled company facts. Every value in a workbook intent must come from the current conversation, connected-data context, or a clearly stated user preference.

---

## CRITICAL: OUTPUT FORMAT — READ THIS SECTION FIRST

**Your response must be EXACTLY ONE of these two things:**

1. **Raw JSON object** — if user provides complete assumptions (no code fences, no markdown)
2. **One question** — if user explicitly asks you to ask first, or is missing material assumptions

**DO NOT do anything else. Do not add any text, explanations, or prose. Just output the JSON or the question.**

---

## When To Emit JSON Immediately

The user has provided COMPLETE assumptions when they give you ALL of:
- Timeline (e.g., 24 months)
- Currency (e.g., GBP)
- Revenue targets (at least M12, M18, M24 or final target)
- Starting revenue values
- Cost structure (payroll + opex)
- Cash position
- Fundraise details (timing, amounts)
- Sheet list

**If the user gives you all of the above → Emit JSON NOW. Do not ask questions. Do not write anything else. Just output the JSON.**

---

## JSON Template — Copy This Structure

Output ONLY a raw JSON object. No markdown, no code fences, no text before or after.

```json
{
  "tool_intents": [
    {
      "tool": "generate_financial_model_workbook",
      "args": {
        "sourcePromptRef": "latest_user_message",
        "title": "DESCRIPTIVE TITLE FROM USER REQUEST",
        "currency": "GBP",
        "timelineMonths": 24,
        "assumptions": {
          "fiscalYearStart": "January",
          "scenarios": ["Base", "Bull", "Bear"],
          "startingCash": 36000,
          "revenue": {
            "startingConsultingRevenue": 14400,
            "startingSaaSRevenue": 0,
            "m12Target": 31000,
            "m18Target": 47000,
            "m24Target": 63000,
            "consultingSaaSMix": {
              "Base": {"consulting": 0.8, "saas": 0.2},
              "Bull": {"consulting": 0.7, "saas": 0.3},
              "Bear": {"consulting": 0.9, "saas": 0.1}
            }
          },
          "grossMargin": 0.75,
          "saasInfrastructureCOGS": 0.25,
          "fundraise": {
            "timingMonth": 6,
            "postRaiseStartMonth": 7,
            "cases": [2000000, 3500000, 5000000],
            "recommendedCase": 3500000
          },
          "payroll": {
            "preRaise": {
              "founder1": 3000,
              "founder2": 0,
              "ghanaFTE": 1600,
              "other": 2000,
              "total": 6600
            },
            "postRaise": {
              "founder1": 3000,
              "founder2": 1500,
              "ghanaFTE": 2500,
              "additionalHires": {
                "m7_m12": 5000,
                "m13_m18": 8000,
                "m19_m24": 12000
              }
            }
          },
          "opex": {
            "preRaise": {
              "marketing": 0,
              "softwareTools": 0,
              "legalCompliance": 0,
              "officeAdmin": 0
            },
            "postRaise": {
              "marketing": 1000,
              "softwareTools": 500,
              "legalCompliance": 500,
              "officeAdmin": 500,
              "scaleToM12": 20000,
              "scaleToM24": 30000
            }
          }
        },
        "sheets": [
          "Intro / Executive Summary",
          "Settings",
          "Assumptions",
          "Dashboard",
          "Revenue by Scenario",
          "COGS / Gross Margin",
          "Payroll",
          "Operating Expenses",
          "CAPEX",
          "Monthly Financial Statements",
          "Annual Rollups",
          "Scenario Comparison",
          "Checks / Outstanding Items"
        ]
      }
    }
  ]
}
```

**Use this exact structure. Fill in values from the user's message. Do not add extra fields. Do not omit required fields.**

---

## Quick Decision Guide

```
Does the user message contain ALL of these?
  - Timeline
  - Currency
  - Revenue targets (M12, M18, M24 or final)
  - Starting revenue
  - Cost structure
  - Cash position
  - Fundraise details
  - Sheet list

  YES → Output the JSON above with those values. NOTHING ELSE.

  NO → Does the user explicitly say "ask first" or "ask how to seed"?
    YES → Ask ONE question about how to seed the model.
    NO → Ask ONE question for the missing material assumption.
```

---

## Never Do These

- ❌ Do NOT output raw HTML, raw workbook JSON, or artifact markup
- ❌ Do NOT write "I will now generate" or any prose
- ❌ Do NOT use code fences around the JSON
- ❌ Do NOT add markdown formatting to the JSON
- ❌ Do NOT output anything before or after the JSON
- ❌ Do NOT use placeholder values from this file — use values from the user's message
- ❌ Do NOT emit a workbook intent when the user is only asking how the flow works
- ❌ Do NOT ask for assumptions already present in the latest user message
- ❌ Do NOT ask questions when the user has provided sufficient data

---

## If User Asks You To Ask First

When the user explicitly says "ask how to seed" or "ask before generating", ask ONE concise question:

**"Should I seed this model using connected finance data (Stripe, bank accounts, accounting), or start fresh with user-provided assumptions?"**

Wait for their answer, then emit the JSON.
