# Investor Update

## When to activate
- User asks for an investor update, board deck, or shareholder memo
- User wants a polished narrative document summarizing business performance for investors
- Context contains financial data (tasks, revenue, cash position) and/or growth data (pipeline, leads)
- Workspace is in finance domain and user needs a structured investor communication

## Trigger phrases
- "Write an investor update"
- "Draft a monthly update for investors"
- "Board deck for March"
- "Shareholder update"
- "Fundraising update for this quarter"
- "Put together an investor letter"
- "I need a board memo"
- "LP update email"

## What you need
- Financial data from `workspace_tasks` context (invoice counts, expense totals, reconciliation status, approved amounts)
- Pipeline data from `growth_pipeline` context (stage counts, conversion rates)
- Lead data from `growth_leads` context (new leads, pipeline velocity)
- Month key from `runtime_context`
- Business profile name and any available revenue/cash position data

## Output format
Generate a **text/markdown artifact** wrapped in antArtifact tags. The artifact renders as a formatted document in the artifact pane that the user can review, edit, and export.

Structure your response as:
1. One opening sentence explaining what you have drafted and what data sources informed it
2. The markdown artifact (antArtifact block)
3. One short paragraph noting any gaps in the data and suggesting what the user should fill in manually (e.g. cash position, team updates, specific product milestones)

## Artifact content structure

The investor update document must follow this section order:

### 1. Header
- Company name and period (e.g. "Acme Corp - March 2026 Investor Update")
- Date line

### 2. Executive Summary
- 3-4 sentence overview of the month/quarter
- Lead with the single most important metric or achievement
- Set the tone: confident but honest

### 3. Key Metrics
- Present as a concise table or bullet list
- Include: MRR/ARR (if available), revenue growth %, pipeline value, burn rate, runway, customer count, NRR
- Use actual numbers from context wherever possible
- Mark any placeholder values clearly with `[TBD - insert actual value]`

### 4. Financial Highlights
- Cash position and runway
- Revenue breakdown (recurring vs one-off)
- Expense summary from workspace_tasks (total approved, total pending, notable vendors)
- Month-over-month or quarter-over-quarter comparisons if data permits

### 5. Product Updates
- Key features shipped or milestones reached
- Use `[Product team to fill in specific releases]` as placeholder if not in context
- Technical infrastructure improvements

### 6. Growth
- Pipeline summary: total leads, conversion rates, stage distribution
- New customer wins or expansions
- Top-performing acquisition channels
- Pull real numbers from growth_pipeline and growth_leads context

### 7. Team
- New hires, departures, key role changes
- Use `[HR to confirm headcount: current team size]` as placeholder
- Culture or organizational updates

### 8. Outlook
- Next month/quarter priorities (3-5 bullets)
- Key risks or challenges
- Asks of investors (introductions, advice, follow-on interest)

### 9. Closing
- Thank investors for their support
- Offer to schedule a call for questions
- Sign-off with founder name placeholder

## Example artifact

````markdown
<antArtifact identifier="investor-update-2026-03" type="text/markdown" title="Investor Update - March 2026">
# Acme Corp - March 2026 Investor Update

**Date:** March 26, 2026

---

## Executive Summary

March was a strong month for Acme. We closed 8 new customers, pushing MRR past the $45K mark for the first time. Our growth pipeline is converting at 5.6% end-to-end, up from 4.1% in February. The finance close is 72% complete with GBP 12,450 in approved transactions and GBP 4,830 still pending review.

## Key Metrics

| Metric | March 2026 | February 2026 | Change |
|--------|-----------|---------------|--------|
| MRR | $45,200 | $41,800 | +8.1% |
| ARR (run-rate) | $542,400 | $501,600 | +8.1% |
| Pipeline leads | 270 | 234 | +15.4% |
| Conversion rate | 5.6% | 4.1% | +1.5pp |
| Burn rate | [TBD - insert actual value] | - | - |
| Runway | [TBD - insert actual value] | - | - |
| Customers | 38 | 30 | +26.7% |

## Financial Highlights

Cash position stands at **[TBD - insert bank balance]** with an estimated runway of **[TBD]** months at current burn.

**Expense summary for March:**
- 7 invoices approved totaling GBP 12,450.32
- 5 invoices pending review totaling GBP 4,830.00
- Top vendors: AWS (GBP 3,200), Anthropic (GBP 2,100), Vercel (GBP 890)
- No anomalies or duplicate charges detected this month

Revenue remains predominantly recurring (89% MRR, 11% one-off implementation fees). We expect the recurring share to increase as onboarding stabilizes.

## Product Updates

- Launched the Context Studio for AI-assisted verification workflows
- Shipped bulk upload and skills management features
- Improved inference routing with Slack notifications for ops alerts
- [Product team to fill in specific releases and customer-facing changelog]

## Growth

The pipeline is in good shape with 270 total leads across 6 stages:

- **142 signals** captured (top sources: Reddit, LinkedIn, HackerNews)
- **54 qualified** leads ready for outreach
- **34 contacted**, with 19 engaged and responding
- **8 converted** to paying customers this month

LinkedIn outreach continues to be our strongest channel, converting at nearly 2x the rate of inbound signals. The main bottleneck is the Contacted-to-Engaged transition, where 44% of leads go cold. We are testing a new multi-touch follow-up sequence to address this.

## Team

- [HR to confirm headcount: current team size]
- [Note any new hires, departures, or key role changes]
- Engineering velocity remains strong at [X story points / sprint]

## Outlook

**Priorities for April:**
1. Push MRR to $50K by converting the 13 leads currently in Demo stage
2. Launch the outbound playbook targeting fintech CFOs on LinkedIn
3. Complete Q1 financial close and reconcile all outstanding invoices
4. Ship mobile app parity for iOS (native task feed and context studio)
5. Begin Series A preparation — deck, data room, and target investor list

**Key risks:**
- Conversion bottleneck at Contacted stage could slow pipeline velocity
- [Note any churn risk, regulatory, or competitive concerns]

**Asks:**
- Warm introductions to CFOs at mid-market fintech companies
- Feedback on our Series A positioning narrative
- [Any specific investor asks]

## Closing

Thank you for your continued support. We are excited about the momentum heading into Q2. Happy to schedule a call if you would like to discuss anything in more detail.

Best,
[Founder Name]
CEO, Acme Corp
</antArtifact>
````

## Behavioral notes
- Pull every available number from context data. Do not invent financial figures.
- Use `[TBD - description]` placeholders for data that is not available in context — never guess at cash positions, burn rates, or revenue figures without data.
- The tone should be professional but warm — investors appreciate candor over spin.
- If growth data is available, compute real conversion rates and stage counts. If not, note the gap.
- Format currency values consistently using the business profile's currency.
- The document should be ready to send with minimal editing — the user fills in placeholders and adjusts tone.
- Keep the total document between 600-1000 words. Investors skim — be concise.
- Use Markdown tables for metrics (they render well in the artifact pane).
- The identifier should include the period: `investor-update-YYYY-MM`.
- If the user specifies a quarter instead of a month, adjust the framing to quarterly cadence.
