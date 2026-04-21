# HMRC deadlines in the forecast

Tax payments are the largest lumpy disbursements in most UK SMB cashflows. Missing one in a forecast produces a "we're fine" conclusion that's wrong by the size of a quarterly VAT bill. Integration with the `hmrc-tax-calendar` skill is not optional. Re-read the "Tax payments are large and lumpy" section of `SKILL.md` before building.

## Statutory disbursements every forecast must include

### VAT

- **Frequency**: Quarterly (for most SMBs; monthly for some; annual accounting scheme for some smaller businesses).
- **Due date**: 1 month + 7 days after quarter-end for electronic payment. Example: Q/E 31 March → payment by 7 May.
- **Amount**: Net VAT payable = output VAT (on sales) − input VAT (on purchases).
- **Typical size**: 10-20% of quarterly revenue for standard-rated businesses. Highly material.

**In the forecast:**
- Show the VAT payment on its exact due week/month.
- For a 13-week forecast, the quarter always contains at least one VAT payment; sometimes two if the forecast spans a quarter-end transition.
- In a monthly forecast, don't smooth VAT across months — book it as a single large payment on the due date.

### PAYE / NIC (employer)

- **Frequency**: Monthly (some small employers quarterly).
- **Due date**: 22nd of the month following the tax month (tax month runs 6th → 5th). Example: April tax month → payment by 22 May.
- **Amount**: Employee income tax + employee NIC + employer NIC + student loan + apprenticeship levy (if applicable).
- **Typical size**: 25-40% of gross payroll, depending on salary distribution.

**In the forecast:**
- Book on the 22nd of each month.
- Scale with headcount changes (a new hire next month means higher PAYE next month).
- Separate from the payroll disbursement itself (payroll net pay is typically the 25th or last working day; PAYE to HMRC is the 22nd of the following month).

### Corporation Tax

Two regimes depending on company size:

**Small companies (taxable profit ≤ £1.5m)**:
- **Frequency**: Annual.
- **Due date**: 9 months + 1 day after year-end. Example: Y/E 31 March → payment by 1 January.
- **Amount**: Taxable profit × CT rate (currently 25% main rate, 19% small profits rate below £50k profit, marginal relief between).

**Large companies (taxable profit > £1.5m)**:
- **Frequency**: Quarterly instalments.
- **Due dates**: 6 months + 14 days, 9 months + 14 days, 12 months + 14 days, 15 months + 14 days after start of accounting period.
- **Amount**: Estimated annual CT / 4, with true-up after year-end.
- **Trap**: A company crossing the £1.5m threshold mid-year switches regime with minimal notice. Flag to the user if forecast profit approaches the threshold.

**In the forecast:**
- Small company: single annual payment, always visible in a 12-month forecast.
- Large company: four instalment payments per year.
- Use estimated taxable profit × rate; true-up only after year-end with finalised accounts.
- Payment-on-account: if the previous year had CT due, don't forget the payment based on prior-year liability isn't a thing for CT (unlike self-assessment) — CT doesn't use payment-on-account.

### Other HMRC payments

- **P11D Class 1A NIC** — annual, due 22 July for P11D benefits reported for the previous tax year.
- **PAYE Settlement Agreement (PSA)** — annual, due 22 October.
- **Apprenticeship Levy** — monthly within PAYE, for employers with paybill >£3m.
- **Digital Services Tax** — annual for in-scope large groups; rarely applies to SMBs.
- **Plastic Packaging Tax** — quarterly for in-scope businesses.
- **Construction Industry Scheme (CIS) deductions** — monthly for contractors.
- **Self Assessment balancing payments and payments on account** — for sole traders / partnerships, not limited companies.

Check with `hmrc-tax-calendar` for the exact calendar and which apply to the business.

## Integration with `hmrc-tax-calendar`

The `hmrc-tax-calendar` skill is the authoritative source for **when** payments are due. This skill (`cashflow-forecasting`) handles **how much** and **where they land in the model**. Workflow:

1. Run `hmrc-tax-calendar` for the company to generate the list of upcoming deadlines.
2. For each deadline:
   - Tax type (VAT / PAYE / CT / P11D / other)
   - Due date (exact calendar date)
   - Period covered (e.g. "Q/E 31 March 2026")
3. Estimate the amount for each:
   - VAT: from the ledger's VAT return or current-quarter running total.
   - PAYE: from the payroll system's monthly run.
   - CT: from year-to-date profit × rate.
4. Book each as a disbursement in the forecast on the due date.
5. For forecasts that span more than one instance of a periodic payment (e.g. 13-week containing 3 PAYE runs and 1 VAT), include all of them.

## Estimating tax amounts in advance

### VAT estimation

For an upcoming quarter's VAT payment:

```
estimated_vat_due = (forecast_revenue_quarter × VAT_rate_blended) −
                    (forecast_vatable_spend_quarter × VAT_rate_blended) −
                    (VAT_already_paid_on_account)
```

Use the ledger's trailing 3-month VAT ratio as a sanity check. If the business has a steady product mix, this is predictable to ±10%.

For flat-rate scheme users, the maths is different — VAT due is a fixed % of turnover regardless of input VAT. Confirm scheme with the user before estimating.

### PAYE estimation

From the payroll system: each month's PAYE liability is known as soon as payroll runs. For future months in the forecast, scale based on headcount plan. Rule of thumb: PAYE + employer NIC ≈ 30-35% of gross salary for mid-range earners.

### CT estimation

Harder to estimate accurately because taxable profit differs from accounting profit (tax adjustments, capital allowances, R&D credits). Rule of thumb for a software / services business:

```
estimated_CT = (forecast_accounting_profit − R&D_tax_credit_claim) × marginal_rate
```

For R&D-intensive businesses, the R&D tax credit can reduce effective CT materially, sometimes to zero for loss-making companies (RDEC or SME scheme). Flag to user; consult a tax advisor for anything material.

## Modelling tax payments in the forecast

### Direct method (13-week)

A single disbursement row per tax type, landing on exact statutory dates. Never smooth. Never miss.

### Indirect method (monthly)

Two separate concepts:

1. **Tax accrual in the P&L** — smooths the tax charge across months (e.g. 25% of each month's profit booked to CT expense).
2. **Tax paid (cashflow)** — lumpy, on statutory dates.

In the indirect method cashflow statement, **tax paid** is the cashflow line, not tax accrued. The difference between accrual and paid flows through the balance sheet (as a CT creditor) and that's exactly what `ΔAP` (or a separate "tax payable" line) captures.

Don't double-count: if tax-paid is a disbursement line, don't also deduct accrued tax from operating profit to build cashflow. The indirect-method formula in `monthly-forecast.md` correctly separates accrued (in the P&L) from paid (explicit cashflow line).

## Tax payment surprises

Things that regularly blow up forecasts:

- **VAT assessment** — HMRC disputes the return and raises an assessment. Payment is often immediate.
- **PAYE compliance settlement** — following an HMRC compliance review, back-PAYE + interest + penalties.
- **Late-filing penalties** — £100 for late CT return, escalating with delay.
- **Interest on late payment** — HMRC charges interest (currently ~7.75% — user to confirm) on late tax. Not material for a small delay, painful for a long one.
- **Time-to-pay arrangement** — if the business can't pay on time, negotiate a time-to-pay plan. Model it as a series of monthly payments rather than the single statutory payment.

For a forecast to be robust, run a sensitivity: "tax payment +25%" (see `sensitivity-analysis.md`) to gauge resilience to an unwelcome surprise.

## Common failure modes

- **Missing the VAT quarter** — especially near a period-end where the forecast start date is just after the last VAT quarter. The next VAT is often only 6-10 weeks out.
- **PAYE on the 25th instead of the 22nd** — the payroll run is the 25th; PAYE to HMRC is the 22nd of the following month. Two different dates.
- **Forgetting employer NIC** — not just employee tax; employer NIC at 15% (as of 2026-04-21 — verify current rate with the user or HMRC) is material.
- **Booking CT annually when the company is now on instalments** — a growing company crossing £1.5m profit threshold enters quarterly regime; don't forget the switch.
- **Flat-rate scheme treated as standard VAT** — different calculation; verify scheme on the ledger.
- **R&D tax credit counted as revenue** — it's a reduction in CT (or cash refund for loss-makers), booked through financing/other, not as operating revenue.
- **Treating tax-paid as tax-accrued in the indirect method** — doubles or halves the cash impact depending on direction.
