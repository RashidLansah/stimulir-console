# KPI definitions & benchmarks

Every KPI in the dashboard gets recomputed each period from the new-period data. Do not roll forward last month's numbers. Definitions and benchmarks below are the well-established ones — don't invent sector-specific benchmarks unless the user provides them.

## Output format

In the KPI dashboard workbook (via the `xlsx` skill) show, per KPI:

- **Current period** value.
- **Prior period** value.
- **Trend** — 6-12 month sparkline.
- **Target / benchmark** — either the user's internal target or the well-known benchmark below.
- **Status** — on / off track (green / amber / red).

Report benchmarks with their source and vintage. Don't present them as absolutes.

## Revenue KPIs

### Gross margin %

```
Gross margin % = (Revenue − COGS) / Revenue
```

- Calculation period: current month, trailing 3 months (smoothed), YTD.
- SaaS benchmark: **75-85%** for mature SaaS; 60-75% for SaaS with heavy services / hosting; 40-60% for marketplaces; 20-40% for transactional / payments businesses.
- Below-target gross margin is usually a COGS-classification issue before it's a pricing issue. Review what's in COGS before concluding margin is structurally weak.

### MRR / ARR

```
MRR = sum of monthly recurring revenue from active subscriptions on the last day of <PERIOD>
ARR = MRR × 12
```

- Distinguish contractual ARR (signed contracts) from billed ARR (being billed now). Most VC reporting uses contractual.
- Break out by: new, expansion, contraction, churn. The net movement equals the period's ARR change.

### Net new ARR

```
Net new ARR = (new ARR + expansion ARR) − (churned ARR + contraction ARR)
```

- Report monthly and quarterly. Used in magic number and burn multiple.

## Retention KPIs

### Net Revenue Retention (NRR)

```
NRR = (Starting ARR + Expansion − Churn − Contraction) / Starting ARR
```

- Calculation period: typically trailing 12 months, or quarterly cohort. Be explicit which.
- > 100% means the existing customer base is growing. 110%+ is excellent for SaaS. Top-decile public SaaS reports 120%+.
- Excludes new logos — this measures the health of the existing base only.

### Gross Revenue Retention (GRR)

```
GRR = (Starting ARR − Churn − Contraction) / Starting ARR
```

- Caps at 100% (expansion is excluded).
- Exposes churn severity. 90%+ is healthy for SMB SaaS; 95%+ for enterprise SaaS.
- NRR alone can hide a churn problem if expansion is strong. Always report GRR alongside NRR.

### Logo churn

```
Logo churn % = Customers churned in period / Customers at start of period
```

- Revenue-weighted and logo-weighted churn tell different stories — report both.

## Unit economics KPIs

### CAC (Customer Acquisition Cost)

```
CAC = S&M spend in period / new customers acquired in period
```

- Include all S&M spend: salaries, commissions, programmes, tools.
- Allow a sensible attribution lag if sales cycles are long (e.g. CAC = last-quarter's S&M spend / this-quarter's new logos).
- Report blended CAC and, if meaningful, paid-only CAC (excludes organic / referral).

### LTV (Customer Lifetime Value)

```
LTV = ARPU × Gross margin % / Churn rate
```

Where:

- **ARPU** = average revenue per user per period (consistent period with churn).
- **Gross margin %** = fully-loaded gross margin, not contribution margin.
- **Churn rate** = revenue churn % per period (not logo churn).

If churn rate is very low (< 1% / month), the LTV formula explodes. Cap the implied customer life at a sensible horizon (e.g. 5-7 years) to avoid misleading numbers.

### LTV:CAC

```
LTV:CAC = LTV / CAC
```

- Benchmark: **≥ 3** is the common target. < 1 means unit economics are underwater.
- Report with the payback number — LTV:CAC and payback answer different questions.

### CAC payback

```
CAC payback (months) = CAC / (ARPU × Gross margin %)
```

- Benchmark: **< 12 months** is common for SMB SaaS; < 18 months for enterprise SaaS; < 24 months on stretch.
- Use monthly ARPU and gross margin to get the answer in months.

## Efficiency KPIs

### Rule of 40

```
Rule of 40 score = Revenue growth % (YoY) + EBITDA margin %
```

- Benchmark: **≥ 40** for healthy SaaS. Public SaaS uses this as the headline efficiency metric.
- Growth and margin are both valid paths to 40 — a 60% growing company at −20% margin is as healthy as a 10%-growing company at 30% margin, on this metric.
- Only meaningful for SaaS with some scale (> £5m ARR). Below that, growth dominates.

### Magic number

```
Magic number = (Current-Q ARR − Prior-Q ARR) × 4 / Prior-Q S&M spend
```

- Mamoon Hamid (Kleiner Perkins) original definition. Uses quarterly ARR change × 4 (annualised) over prior-quarter S&M.
- Benchmark: **> 1.0 = go harder on S&M**; 0.5–1.0 = steady; < 0.5 = rethink GTM.
- Attribution lag (S&M spend in Q1 drives ARR in Q2) is why you use *prior-quarter* S&M.

### Burn multiple

```
Burn multiple = Net burn / Net new ARR
```

- David Sacks / Klinger definition.
- Net burn = cash out − cash in from operations (NOT from financing).
- Net new ARR per `Revenue KPIs` above.
- Benchmark: **< 1 = great, 1-2 = good, 2-3 = suspect, > 3 = struggling**.
- Period: usually quarterly. Monthly readings are noisy.

### Gross burn / net burn / runway

```
Gross burn (monthly) = operating cash outflows (monthly average over trailing 3 months)
Net burn (monthly) = gross burn − operating cash inflows
Runway (months) = cash on hand / net burn
```

- Runway is the most-read KPI on any startup board pack. Report it explicitly in the exec summary.
- If net burn is negative (cash-flow positive), state runway as "indefinite at current run-rate" rather than a finite number.

## People KPIs

### Headcount

- Total FTE at period end, vs plan.
- Net hires (new − leavers) in period.
- Breakdown by function (S&M / R&D / G&A / COGS) — ties to the departmental P&L.

### Revenue per FTE / ARR per FTE

```
ARR per FTE = ARR / average FTE over period
```

- Benchmark varies widely by stage and segment. A useful trend line rather than an absolute target.
- Top-decile public SaaS: > $300k ARR per FTE. Early-stage SaaS: $100-200k.

### Cost per hire

```
Cost per hire = Total recruiting cost (agency fees, tooling, referral bonuses) / Hires in period
```

## Customer KPIs

- Customers at period end.
- New logos in period.
- Churned logos in period.
- NPS / CSAT if measured — report with response rate.
- DAU / WAU / MAU for product-led businesses — include engagement ratios (DAU/MAU).

## Cash KPIs

- Cash on hand at period end.
- Change in cash vs prior period.
- Runway (see above).
- Facility availability (undrawn debt, revenue-based finance headroom).

## KPI dashboard layout

One page per audience. Executive version (15-20 KPIs on a single page) vs operational version (all of the above, plus backup data).

Group by theme: **growth** (ARR, net new ARR, growth %), **efficiency** (magic number, burn multiple, rule of 40), **unit economics** (CAC, LTV, LTV:CAC, payback), **retention** (NRR, GRR, logo churn), **people** (headcount, ARR/FTE), **cash** (runway, burn).

Every KPI shows: value, trend, target, status. No exceptions.
