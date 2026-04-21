# Directors' NIC

Directors of limited companies have an **annual earnings period** for NI — regardless of pay frequency. This stops directors minimising NI by taking most of their pay in one month and none the rest. There are two permitted calculation methods: **cumulative (annual)** and **alternative (period)**. Pick one per director per tax year.

## Why directors are different

Normal (non-director) employees have a weekly or monthly earnings period. A weekly employee earning £100 one week and £2,000 the next pays NI as if each week was independent — they'd pay no NI in the £100 week.

A director's earnings are pooled across the whole tax year. Thresholds are annual: PT £12,570 and UEL £50,270 (2024/25 and 2025/26 — same). The director pays 8% between PT and UEL, 2% above UEL, calculated on total director earnings from 6 April that tax year.

This is a **legal requirement** under the Social Security (Contributions) Regulations 2001, regulation 8. Not optional.

## Who counts as a director?

- Anyone named on Companies House as a director of the company (AP01 filed).
- Non-executive directors who receive fees from the company.
- **Shadow directors** — people whose instructions the board follows, even if not formally appointed. HMRC may challenge on a facts-and-circumstances basis.

Company secretaries are **not** directors for NIC purposes unless they're also a director.

## Method 1 — Cumulative (annual earnings period) — default

This is HMRC's default method. Every pay period, re-calculate NI on total YTD director earnings using annual thresholds, then subtract NI already paid YTD.

### Example — monthly-paid director with £12,000/month salary, 2025/26

| Month | YTD earnings | YTD NI (employee) | YTD NI (employer at 15%, ST £5,000) |
|-------|--------------|-------------------|--------------------------------------|
| 1 | 12,000 | 0 (still below PT £12,570 annual? Actually £12k > £5k ST so ER NI kicks in; EE NI still 0 because below PT £12,570 annual.) | (12,000 − 5,000) × 15% = 1,050 |
| 2 | 24,000 | (24,000 − 12,570) × 8% up to UEL = 914.40 | (24,000 − 5,000) × 15% = 2,850 |
| 3 | 36,000 | (36,000 − 12,570) × 8% up to UEL = 1,874.40 | (36,000 − 5,000) × 15% = 4,650 |
| 4 | 48,000 | (48,000 − 12,570) × 8% up to UEL = 2,834.40 | (48,000 − 5,000) × 15% = 6,450 |
| 5 | 60,000 | (50,270 − 12,570) × 8% + (60,000 − 50,270) × 2% = 3,210.60 | (60,000 − 5,000) × 15% = 8,250 |

Period NI (employee) = YTD NI − NI paid in prior periods. E.g. month 5: 3,210.60 − 2,834.40 = £376.20.

### When it works well

- Director pay is **lumpy** — bonus paid once a year, low regular salary.
- Director wants to maximise the amount earned before NI starts (doesn't kick in until YTD > £12,570).
- Director doesn't care about smooth monthly take-home figures.

### Gotcha: director appointed mid-year

If the director is appointed part-way through the tax year (e.g. July), their annual threshold is **pro-rated** from the date of appointment to 5 April next. Use weeks-since-appointment out of 52.

If the director **resigns** before the tax year ends, their annual threshold is **not** pro-rated — the full annual allowance applies to their pay up to date of leaving. This asymmetry often produces a refund of employee NI in the final period.

## Method 2 — Alternative (period earnings) — with annual reconciliation

Calculate NI on a normal period basis (weekly or monthly thresholds) for most of the year, then reconcile back to the annual position on the **final pay period of the tax year** (or leaving period).

### How it works

- Month 1 through month 11: calculate as if a normal employee with monthly thresholds.
- Month 12 (or final period): recalculate the whole year using annual thresholds. The difference between annual-calculated NI and cumulative period NI paid YTD is the month-12 adjustment — could be a catch-up payment or a refund.

### Why use it

- Director pay is **smooth** (same salary every month).
- Cash flow / take-home predictability matters more than tax optimisation.
- Director doesn't want to pay a big NI lump in the early months of the year.

### The reconciliation trap

The alternative method has one specific gotcha: the final period's NI can be **large** if the director's pay was back-loaded (e.g. bonus in month 12). Payroll must always run the annual calculation on the final pay run and adjust — forgetting this is one of the most common director-NI errors.

## How to record the method on FPS

FPS per-employee block includes:

```json
"employment": {
  "directorIndicator": true,
  "directorNicMethod": "ANNUAL",     // or "ALTERNATIVE"
  "directorAppointmentDate": "2024-06-15"
}
```

`directorAppointmentDate` is required when the director was appointed mid-year. For directors in post at the start of the tax year, set the date to 6 April (or earlier).

## Switching methods

- Can be changed at the **start of a tax year**. Reflect the new method on the first FPS of 6 April+.
- Can **not** be changed mid-year without HMRC agreement.
- The method doesn't affect total annual NI (both methods arrive at the same annual figure) — only the monthly cash-flow timing.

## NIC on dividends

Dividends are **not** subject to NIC (for either director or company). This is why owner-managed companies commonly pay directors a low salary (up to ST £5,000 in 2025/26 to avoid employer NI) plus dividends on top.

Strategy consideration for 2025/26:

- Director salary at or just below ST £5,000 annual: no employer NI, no employee NI, no income tax.
- Director salary between ST £5,000 and PT £12,570: no employee NI, no income tax, but employer NI at 15% on the excess. Small Companies can use Employment Allowance to cover up to £10,500 of employer NI but **not if the director is the only employee** (single-director exclusion).
- Director salary at or just above PT £12,570 up to PA £12,570: matches personal allowance, still no income tax, small amount of NI.

This is tax planning territory — outside the mechanical payroll scope. Confirm the director's chosen salary level with their accountant before running payroll; don't invent a salary.

## Common mistakes

- **Running a director on weekly/monthly NI without annual reconciliation**. Illegal. Must be annual (cumulative) or alternative-with-reconciliation.
- **Forgetting the year-end reconciliation** on the alternative method. Month 12 FPS must include the catch-up adjustment.
- **Applying Employment Allowance to a single-director company**. Not allowed unless there's a second employee paid above ST.
- **Treating a shadow director as a regular employee**. If HMRC identifies them as a director, the back-liability is the employer's problem.
- **Using the wrong appointment date**. Pro-rating the annual threshold depends on the exact appointment date — check Companies House if unsure.
