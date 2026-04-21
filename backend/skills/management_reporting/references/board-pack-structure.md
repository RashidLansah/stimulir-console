# Board pack structure

Typical board pack is 15-25 slides. More than 30 and the board won't read it; fewer than 10 and you're probably hiding something. Build via the `pptx` skill (see `pptx-output.md`). The shape below works for most VC-backed UK SMBs — trim sections that don't apply.

## Standard section order

1. **Cover & agenda** (1 slide)
2. **TL;DR / exec summary** (1 slide)
3. **P&L summary** (1-2 slides)
4. **Balance sheet & working capital** (1 slide)
5. **Cashflow & runway** (1-2 slides)
6. **KPI dashboard** (1-2 slides)
7. **Customer metrics** (1-2 slides)
8. **Go-to-market update** (1-2 slides)
9. **Product & engineering update** (1-2 slides)
10. **People & hiring** (1 slide)
11. **Risks** (1 slide)
12. **Asks** (1 slide)
13. **Appendix** (as needed)

Resequence by what the specific board cares about, but keep TL;DR, KPIs, cash/runway, risks, and asks — always.

## 1. Cover & agenda

- `<COMPANY_NAME>` board pack, `<PERIOD>`, prepared `<DATE>`, marked DRAFT / FINAL.
- Meeting date, attendees, location / dial-in.
- Agenda: a numbered list matching the sections below.

## 2. TL;DR / executive summary

One slide, three bullets top, three bullets bottom.

- **Top** — three things that went well (headline numbers, wins, progress against strategy).
- **Bottom** — three things that didn't (misses, churned customer, delay) plus any material risks.
- **Numbers strip** at the bottom: ARR, growth %, burn, runway months, NRR, headcount. One row, six numbers, vs target.

The exec summary is the only slide most board members read before the meeting. Treat it as the pack.

## 3. P&L summary

Board-version of the full management accounts P&L — aggregated to function level, not every GL account.

```
                    <PERIOD> act    <PERIOD> bud    Var    YTD act    YTD bud    Var
Revenue             £X              £X              £X     £X          £X          £X
Gross profit        £X              £X              £X     £X          £X          £X
  GM %              X%              X%              —      X%          X%          —
S&M                 £X              £X              £X     £X          £X          £X
R&D                 £X              £X              £X     £X          £X          £X
G&A                 £X              £X              £X     £X          £X          £X
EBITDA              £X              £X              £X     £X          £X          £X
```

Below the table, 3-5 lines of commentary per `commentary-writing.md`. Not a wall of text — the detailed variance commentary lives in the management-accounts workbook, not on a board slide.

## 4. Balance sheet & working capital

Summarised BS (non-current assets, current assets, current liabilities, net working capital, non-current liabilities, equity). Plus working-capital snapshot: receivables, DSO, payables, DPO, deferred revenue.

Key commentary: any material movement in working capital and its cash impact.

## 5. Cashflow & runway

- Opening cash → operating cash → investing → financing → closing cash, for the period and YTD.
- Cash curve chart: actual trailing 12 months + forecast next 12 months.
- **Runway number in bold** — months at current run-rate, plus scenario (base, conservative, stretch).
- If runway < 12 months, state explicitly what the fundraise / cost-reduction plan is. If < 6 months, this needs to be the centre of the meeting.

Cashflow and runway data comes from the `cashflow-forecasting` skill.

## 6. KPI dashboard

One slide with the executive subset (see `kpi-definitions.md`):

- ARR, net new ARR, growth %
- NRR, GRR, logo churn
- Gross margin %
- CAC, LTV, LTV:CAC, payback
- Rule of 40, magic number, burn multiple
- Headcount

Every KPI: value, trend, target, status colour. No more than 12-15 on the slide — overflow to appendix.

## 7. Customer metrics

- New logos in period (name and ARR if small enough to list).
- Churned logos in period (name, ARR, reason).
- Expansion wins.
- Pipeline: coverage ratio (pipeline / target), win rate, average cycle length.
- Cohort retention chart (optional — powerful if the story is good).

Named churn is uncomfortable to present but critical. Investors notice if you stop naming churn when it gets bad.

## 8. Go-to-market update

CRO / Head of Growth section:

- Quarter-to-date vs target.
- Pipeline generation, coverage, conversion rates.
- New segments, new geos, new pricing tests.
- What's working, what isn't.

Keep to 1-2 slides unless GTM *is* the strategic question this board meeting.

## 9. Product & engineering update

CTO / Head of Product section:

- Shipped in period: headline features, not a changelog.
- On track / slipped for the next period.
- Engineering metrics (velocity, incidents, uptime) if measured and if the board cares.
- Hiring needs.

## 10. People & hiring

- Headcount at period end vs plan.
- New hires (name, role, start date).
- Leavers (role, reason category — voluntary / involuntary / redundancy).
- Open roles by function and status.
- DEI metrics if tracked.
- Manager bandwidth / hiring-manager capacity.

## 11. Risks

A one-slide risk register. Four columns: risk, likelihood, impact, mitigation. 5-8 rows.

Be honest. A board pack that says "no material risks" in a fundraising-quarter company has zero credibility. Typical risks at SMB/startup scale:

- Concentration risk (top 3 customers = X% of ARR).
- Runway risk (if < 12 months).
- Key-person risk.
- Pricing / competition risk.
- Hiring pipeline risk.
- Regulatory change.

## 12. Asks

Specific asks from the board. Not "thanks for your support".

- Intros to named companies / people.
- Hiring help for specific open roles.
- Strategic advice on a concrete decision.
- Pricing / positioning feedback.
- Introductions to next-round investors.

Even one specific ask beats a page of generic ones. Track asks across meetings — what was asked last quarter, what came of it.

## 13. Appendix

Anything the board might want but doesn't need front-and-centre:

- Full management accounts (P&L / BS / CF).
- Full variance commentary.
- Cohort tables.
- Customer list (if small).
- Product roadmap detail.
- Organisation chart.
- Cap table summary.

Flag appendix slides in the agenda as "appendix — for reference".

## Quarterly vs monthly packs

For monthly packs, cut Q8 and Q9 down to a single combined slide, and the appendix is usually not needed. Monthly packs run 10-15 slides.

For quarterly packs, add:

- Strategic update (1-2 slides) — progress against annual goals.
- Fundraise / capital planning (if in-flight).
- OKR check-in.

For end-of-year packs, add:

- Year-end review vs annual plan.
- Next-year plan draft (for board input).

## Tone rules

- Headline every slide with the conclusion, not the topic. "Gross margin down 3 ppts on enterprise onboarding costs" beats "Gross margin".
- Numbers in the body, commentary in the footer — don't interleave.
- One idea per slide. Two charts per slide maximum.
- Dark mode looks expensive on screen and is unreadable on paper — use a light template and assume someone will print it.
- No clip-art, no animations, no transitions.
- Consistent footer on every slide: `<COMPANY_NAME> | <PERIOD> | CONFIDENTIAL`.

## Pre-meeting process

- Draft sent to the chair 48-72 hours before the meeting.
- Chair's edits reflected in the final version.
- Final sent to the board 24-48 hours before the meeting (the board needs reading time — sending on the morning of is bad form).
- Approval gate: show the audience list and confirm before distribution.
- Distribution: board portal (Diligent, BoardDocs, Savvy), dataroom, or a restricted Google Drive share. Avoid email attachments for the full pack — include a link, not the file.
