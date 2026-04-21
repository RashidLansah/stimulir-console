# Payments on account, balancing payment, and SA303

Self Assessment tax is paid in up to three instalments per year:

1. **First payment on account (POA1)** — due **31 January** (same day as the return for the previous year)
2. **Second payment on account (POA2)** — due **31 July**
3. **Balancing payment** — due **31 January** the following year

Each POA is **50% of the prior year's SA tax liability** (excluding CGT and Student Loan). At the end of the year, the balancing payment reconciles the actual liability against the two POAs already made — settling the difference either way.

## Example — how the cycle rolls

For a taxpayer whose **2023/24** tax liability is £8,000 (£7,000 income tax + NI, £1,000 CGT):

- **31 January 2025**: balancing payment for 2023/24 **plus** POA1 for 2024/25.
  - 2023/24 balancing = £8,000 − POA1 and POA2 already paid during 2023/24 cycle
  - POA1 for 2024/25 = (£8,000 − £1,000 CGT) × 50% = **£3,500**
- **31 July 2025**: POA2 for 2024/25 = **£3,500**
- **31 January 2026**: balancing payment for 2024/25 (actual 2024/25 liability minus £3,500 + £3,500 paid) **plus** POA1 for 2025/26.

So on **31 January** there is **always** both last year's balancing payment and next year's first POA. The total due on that date is typically the largest bill of the year — always surface this in the approval gate.

## When payments on account are **not** due

POA is not required if:

- The prior year's SA tax liability (excl. CGT) was **under £1,000**, **or**
- **80% or more** of that liability was collected at source (PAYE, deduction at source on interest/dividends, or CIS withholding for subcontractors).

Both conditions are computed from the prior year's finalised return. If either holds, the next year needs only a single balancing payment on 31 January. This is common for:

- Employees with small untaxed side income
- Directors whose dividend tax is small compared to PAYE
- Retirees whose PAYE on pension covers most of the liability

## What's included and excluded in the POA calculation

**Included** in the POA base:

- Income tax
- Class 4 NI (self-employed partners and sole traders)

**Excluded**:

- Capital Gains Tax
- Student Loan repayments via SA
- Class 2 NI (voluntary from 2024/25)
- HICBC (sometimes excluded — treat carefully)
- Tax on foreign income **already** covered by a unilateral / treaty credit

This matters because a one-off CGT event won't inflate next year's POA — but a recurring rental profit will.

## SA303 — claim to reduce payments on account

If the taxpayer expects a **lower tax liability** for the current year (retirement, stopped trading, large one-off bonus drop-off, business losses), file **SA303** to reduce POA. Must be filed **before** the POA due date where possible.

Grounds to reduce:

- Genuine expected fall in income (retirement, career break, business downturn)
- Loss claim expected for the year
- Known change in circumstances (marriage, divorce, tax-code change)

**Do not reduce** merely because cash flow is tight — HMRC charges interest on any under-reduced amount. Over-reduction triggers:

- Interest from the due date on the shortfall (HMRC rate, currently ~7.75% — recalibrated quarterly)
- **Penalty** if the reduction was made negligently or fraudulently

Documentation: keep a note of the reasoning (e.g. "ceased trading 1 May 2024, no expected self-employment profit for 2024/25"). Attach this to the case file.

## Filing SA303

Submit via:

- The HMRC online SA account (taxpayer logs in, navigates to "Reduce payments on account"), **or**
- Paper form SA303 posted to HMRC, **or**
- Agent's office via the online agent account, **or**
- API: `PUT /individuals/business/payments/{nino}/reduce-payments-on-account` (the endpoint name varies by HMRC API version)

Include:

- Taxpayer name, UTR, NINO
- Tax year to which the POA relates
- Reduced POA1 and POA2 amounts claimed
- Reason in the free-text field

## Balancing payment mechanics

The **balancing payment** reconciles:

- Actual tax liability for the tax year just ended
- Minus POA1 and POA2 already paid during that year

If POA > actual liability → **refund** (usually credited automatically, or repaid to a bank account on request).

If POA < actual liability → **balance due 31 January**.

Interest accrues from 1 February on any unpaid balancing payment. Late-payment surcharges:

- **5%** of unpaid tax at 30 days late
- Further **5%** at 6 months
- Further **5%** at 12 months

Plus interest throughout at HMRC's official rate.

## Time to Pay arrangement

If the taxpayer genuinely can't pay by 31 January, they can set up a **Time to Pay (TTP)** plan:

- Available online for self-assessment debts up to **£30,000** via the HMRC TTP service.
- Larger debts: phone HMRC.
- Interest still accrues (at HMRC's rate), but surcharges are suspended if the plan is set up on time and honoured.
- Missed instalments trigger immediate cancellation and resumption of surcharges.

Flag this to the user if the total 31 January bill appears unaffordable — better to set up TTP on time than miss the deadline.

## Worked example — landlord with stable rental income

Taxpayer: £40,000 salary (PAYE covers it), £12,000 net rental profit, no other income, 2023/24.

- 2023/24 SA tax on rental: £12,000 at 20% = £2,400 (basic-rate band remaining after salary)
- PAYE covers 0% of the SA liability (it's all on the side income)
- Since SA liability > £1,000 and PAYE doesn't cover 80%, **POA applies**.

For 2024/25:

- POA1 = £2,400 × 50% = £1,200 due 31 Jan 2025
- POA2 = £1,200 due 31 Jul 2025
- Balancing payment for 2024/25 = actual 2024/25 liability − £2,400 due 31 Jan 2026

## Worked example — director, mostly PAYE

Taxpayer: £80,000 salary (PAYE), £2,000 dividends, 2023/24.

- Tax on £2,000 dividends: within dividend allowance (£1,000 in 2023/24) = £1,000 at 33.75% = £337.50
- SA liability after PAYE = £337.50
- SA liability < £1,000 → **no POA**.

Single payment of ~£337.50 on 31 January 2025. No July payment.

## Worked example — one-off CGT year

Taxpayer has steady £5,000 rental profit annually. In 2024/25 also has a £100,000 BTL gain.

- 2024/25 SA liability: £1,000 (rental IT) + £24,000 (CGT on gain) = £25,000
- POA base for 2025/26 excludes CGT: £1,000
- £1,000 is the threshold — right on the line. Depending on PAYE coverage, probably no POA for 2025/26.
- So 2025/26 has only a balancing payment, not POA.

This is the main reason CGT is excluded — one-off gains shouldn't push recurring-income taxpayers into a POA cycle.

## Approval gate additions when POA applies

When presenting the summary before final declaration, always include:

- Balancing payment for the year just filed
- **Both** POA amounts for the next year
- **Dates**: 31 January (balancing + POA1) and 31 July (POA2)
- Total 31 January cash outflow
- If POA is reduced via SA303, note the claim and reasoning

## Common POA mistakes to catch

- Forgetting POA1 is due on the same day as the balancing payment — user sees only balancing and under-budgets.
- Treating CGT as part of the POA base (it's not).
- Not reducing POA when user has clearly retired, stopped trading, or has a known lower-income year.
- Over-reducing POA "just in case" — interest and potential penalty.
- Confusing POA for last year with this year's balancing — ordering matters.
- Missing the 80% deducted-at-source exemption for employed taxpayers with small side income.
- Forgetting that Class 4 NI is inside the POA base but Class 2 is not.
