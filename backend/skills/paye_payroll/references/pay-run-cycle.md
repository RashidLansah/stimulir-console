# Pay run cycle — end to end

Every pay run follows this ordered sequence. Re-read "FPS must be on or before pay date" and "Approval gate before submit" in `SKILL.md` before each run.

## Step 1 — Gather inputs

Per employee:

- `<PAYROLL_ID>` — stable internal identifier (do not change mid-year; changing it forces a leaver+starter pair on FPS).
- `<NINO>` — National Insurance number. If absent for a new starter, set `nino-absent` and supply DOB, gender, and full address instead.
- Pay elements for the period: basic salary / hourly-rate × hours, overtime, commission, bonus, expenses that count as taxable pay.
- Adjustments: arrears, corrections, statutory payment top-ups.
- Salary sacrifice amounts (pension, cycle-to-work, childcare vouchers where grandfathered).
- Attachments of earnings (AEO) — priority order matters.
- Student / postgraduate loan plan flags.

Pay frequency is per-employee (weekly / 2-weekly / 4-weekly / monthly). A scheme can mix, but each FPS batch is one frequency.

## Step 2 — Apply tax code notices

Check for any P6 / P9 notices arrived via DPS since the last run. See `tax-codes.md`.

- **P9** (bulk annual) — operative from the first pay period on or after 6 April.
- **P6** (individual mid-year) — operative from the date on the notice, rounded to the next pay period.
- A carry-forward W1/M1 code should revert to cumulative at year start unless HMRC reissues W1/M1.

## Step 3 — Compute gross taxable pay

```
gross_taxable_pay = salary_or_hours_pay
                  + overtime + commission + bonus
                  + taxable_expenses
                  + statutory_payments_paid_out
                  − salary_sacrifice (pension, cycle-to-work)
                  − non-taxable deductions (e.g. PAYE pension under net-pay arrangement — reduces taxable pay at source)
```

Note: pension under **relief-at-source** (typical personal pension) does **not** reduce taxable pay — it's deducted from net. Only **net-pay arrangement** pensions (most occupational schemes) reduce taxable pay for PAYE.

## Step 4 — Compute PAYE income tax

For a cumulative code (e.g. `1257L`):

1. YTD gross taxable pay to date, including this period.
2. YTD free pay = (tax_code_as_number × 10) × (period_number / periods_in_year). For `1257L` monthly period 7: free pay = `12,570 × 7/12 = £7,332.50`.
3. YTD taxable amount = YTD gross − YTD free pay.
4. YTD tax = apply bands (`BR 20%` up to £37,700 YTD band, `HR 40%` up to £125,140 YTD band, `AR 45%` above; Scottish `S` and Welsh `C` differ — see `tax-codes.md`).
5. Period tax = YTD tax − YTD tax already deducted.

For a W1/M1 code: calculate on period pay only with period-prorated free pay (no YTD).

For a `K` code (negative allowance): add the K amount × 10 to taxable pay instead of subtracting free pay. Capped at 50% of pay in any pay period (overflow carries to next period).

## Step 5 — Compute National Insurance

**Employee NI (Class 1 primary)** — 2024/25 and 2025/26 standard rates:

- 0% up to the Primary Threshold (PT) £12,570 annual / £1,048 monthly / £242 weekly
- 8% from PT to UEL (£50,270 annual / £4,189 monthly / £967 weekly)
- 2% above UEL

**Employer NI (Class 1 secondary)**:

- 2024/25: 13.8% above the Secondary Threshold (ST) £9,100 annual / £758 monthly / £175 weekly
- **2025/26: 15% above ST £5,000 annual / £417 monthly / £96 weekly**

Directors use annual earnings period — see `directors-nic.md`. Non-directors use periodic thresholds.

NI categories affect who pays what:

- **A** — standard
- **B** — married woman reduced rate (legacy)
- **C** — over state pension age (no employee NI; employer NI still applies)
- **H** — apprentice under 25 (employer NI 0% up to UST £50,270)
- **J** — deferment (employee NI 2% throughout)
- **M** — under 21 (employer NI 0% up to UST)
- **V** — veteran in first 12 months of civilian employment (employer NI 0% up to VUST)
- **Z** — under 21 + deferment

## Step 6 — Compute other deductions

- **Student loan**: plan-specific thresholds and rates — see `rates-and-thresholds.md`. Always calculated on non-cumulative period pay.
- **Postgraduate loan**: 6% above £21,000 annual.
- **Pension**: per scheme rules; auto-enrolment minimum is 5% employee / 3% employer on qualifying earnings (£6,240–£50,270).
- **AEO**: priority order — Council Tax AEO, then Child Maintenance, then DEAs, then consumer debt AEOs. Each has its own calculation. One AEO may take precedence over another depending on issue date.

## Step 7 — Compute statutory payments

If applicable, calculate SSP / SMP / SPP / ShPP / SPBP — see `statutory-payments.md`. These are **paid to the employee** as part of gross pay, and (if eligible) **reclaimed from HMRC** via EPS.

Reclaim rates 2024/25 and 2025/26:

- Standard employer: 92% of statutory payments (SMP, SPP, ShPP, SPBP). 0% on SSP.
- Small Employer Relief (SER) — total Class 1 NIC in the previous tax year was £45,000 or less: 103% of statutory payments (100% + 3% compensation).

## Step 8 — Calculate net pay

```
net_pay = gross_taxable_pay
        − PAYE income tax
        − employee NI
        − student loan
        − postgraduate loan
        − relief-at-source pension (if any)
        − AEOs
        + non-taxable reimbursements (e.g. business mileage at HMRC rates)
```

## Step 9 — Assemble FPS

Per-employee section plus scheme-level header. Full JSON in `rti-fps.md`. Required fields per employee this period: pay date, pay frequency, taxable pay (period + YTD), tax deducted (period + YTD), employee NIC (period + YTD per category), employer NIC (period + YTD per category), NI category letter, tax code + basis, hours worked band (A < 16, B 16–23.99, C 24–29.99, D 30+, E other), student loan plan + amount, postgraduate loan amount, statutory payments amounts YTD (SMP, SPP, ShPP, SPBP, SSP), pension contributions YTD.

Starter records include starter declaration (A/B/C or continued-employment), previous employment pay & tax from P45 if provided. Leaver records set the leave date.

## Step 10 — Approval gate

Summary for the user:

```
Pay run: <EMPLOYER_NAME> <SCHEME_REF>
Period: Month <N> 2025/26, pay date <YYYY-MM-DD>
Employees paid: <COUNT>
Total gross: £<X>
Total PAYE: £<Y>
Total employee NIC: £<Z1>
Total employer NIC: £<Z2>
Total student loan: £<S>
Total statutory payments paid: £<SP>
Estimated HMRC payment due (by 22nd of next month): £<HMRC_DUE>
```

Ask: *"Submit this FPS?"* Wait for yes.

## Step 11 — Submit FPS

HTTP POST to the RTI API with OAuth token from `hmrc-gateway-auth`. Full call in `api-walkthrough.md`. Store the correlation ID.

## Step 12 — Post-submission

- Tell the user: filing reference (correlation ID), employees processed, total HMRC payment due, payment deadline.
- File any pay slips per scheme practice (out of scope for FPS but usually expected of the payroll agent).
- If an EPS is due this tax month (see `rti-eps.md`), schedule it before the 19th.
- Diarise the HMRC payment by the 22nd (electronic) / 19th (post). Payment reference: `<ACCOUNTS_OFFICE_REF>` + tax-year/month suffix e.g. `25261` for month 1 of 2025/26.

## Common mistakes to avoid

- **Submitting FPS after pay date without a late reason**. Use reason code `G` (reasonable excuse) or `H` (correction) where appropriate.
- **Changing `<PAYROLL_ID>` mid-year**. Forces leaver+starter on HMRC's side and splits YTD incorrectly. If payroll software changes, carry the old ID forward or file an aligned FPS to stitch the record.
- **Forgetting to claim Employment Allowance on the first EPS**. EA is not automatic — it must be flagged on an EPS each tax year. Missing it means overpaying employer NI.
- **Ignoring the cumulative vs W1/M1 flag**. A `1257L` cumulative and `1257L W1/M1` produce very different tax if the employee has swung earnings.
- **Double-paying statutory payments**. The employee gets SMP in their gross pay already; don't also pay it separately. The reclaim (EPS) is the only place that affects the HMRC liability.
