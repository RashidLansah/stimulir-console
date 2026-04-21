# Self Assessment deadlines

Self Assessment is the individual's filing obligation, but for a limited-company context it matters because most directors need to file one. Pinned to the **personal tax year ending 5 April**, not the company's ARD.

## Who needs to file

A company director usually needs to file SA if any of the following apply in the tax year:

- HMRC has issued a notice to file (SA316).
- They took dividends above the dividend allowance.
- They received rental income, foreign income, or other untaxed income > £2,500.
- They are a high earner (> £150,000 total income, or subject to the High Income Child Benefit Charge).
- They realised capital gains above the annual exempt amount.
- They are a partner in a partnership (separate SA800 for the partnership itself).

Some directors with only PAYE-taxed salary and no other income do **not** need to file — but HMRC doesn't proactively de-register, so many file anyway to stay off HMRC's late-filing radar.

## Tax year boundary

- **Tax year 2025/26** = 6 April 2025 to 5 April 2026.
- **Tax year 2024/25** = 6 April 2024 to 5 April 2025.
- All SA deadlines are pinned to the tax year ending 5 April.

## The core deadlines

For a tax year ending 5 April:

| Deadline | What | Notes |
|----------|------|-------|
| 5 October | Register for SA if new to filing | Only applies to first-time filers |
| 31 October | Paper SA100 return | Midnight deadline. Almost no one files on paper now |
| 30 December | Online return if user wants PAYE code adjustment | Optional — lets HMRC collect tax owed < £3,000 via next year's tax code |
| 31 January | Online SA100 return + balancing payment | Midnight deadline |
| 31 January | First payment on account (POA1) for next tax year | Same date as balancing payment |
| 31 July | Second payment on account (POA2) for current tax year | |

Example — tax year 2024/25 (ended 5 April 2025):

| Deadline | Event |
|----------|-------|
| 5 October 2025 | Register if new to SA |
| 31 October 2025 | Paper return |
| 30 December 2025 | Online return (for PAYE coding adjustment) |
| 31 January 2026 | Online return + 2024/25 balancing payment + 2025/26 POA1 |
| 31 July 2026 | 2025/26 POA2 |

## Payments on account (POA)

POAs spread the SA liability across the year:

- Each POA = 50% of the previous year's SA liability (excluding CGT, excluding student loan deductions).
- POA1 due 31 January, POA2 due 31 July.
- At the following 31 January, a balancing payment true-up is made.

**POAs are not always required.** They are not due if:
- Previous year's SA liability was < £1,000, or
- ≥ 80% of that liability was collected at source (PAYE, CIS, etc.).

**Reducing POAs**: the taxpayer can elect to reduce POAs if they know this year's liability will be lower. If they reduce too aggressively, HMRC charges interest on the shortfall from the original POA date — so "reduce to zero" is only safe if there is genuinely zero liability.

## Penalties

Late filing (SA100) — escalating regime:

- 1 day late: £100 immediately, regardless of whether there is tax to pay.
- 3 months late: additional £10/day, up to 90 days (max £900).
- 6 months late: additional £300 or 5% of tax due, whichever higher.
- 12 months late: further £300 or 5%. In serious cases, 100% of tax due.

Late payment:

- 30 days late: 5% of unpaid tax.
- 6 months late: further 5%.
- 12 months late: further 5%.
- Daily interest on top (rate reset quarterly).

Late-filing penalty for the £100 hits even if there is no tax owed. This surprises people who file a nil return late assuming there's no consequence.

## Payments on account — trap example

A director whose 2023/24 SA liability was £8,000 will have:

- 31 January 2025: £8,000 balancing payment + £4,000 POA1 for 2024/25 = **£12,000 total**.

Users routinely forget the POA1 sits on top of the balancing payment. Flag this in the calendar: at the 30/14/7-day warning, show the full amount, not just the year-end balance.

## The "moved job" trap

If a director left employment and is no longer taking dividends, they may no longer need SA. HMRC keeps issuing notices to file until explicitly told to de-register. If the user says "I don't need to file SA anymore", prompt them to formally de-register via HMRC's online service — otherwise late-filing penalties still accrue.

## Partnerships (SA800)

A partnership itself files SA800 (not SA100). Deadlines mirror SA100: paper 31 October, online 31 January. Each partner then files their own SA100 with their share of partnership profits.

Limited companies do not file SA800 — this is only relevant if a director is also in a partnership on the side.

## MTD for Income Tax Self Assessment (MTD ITSA)

Coming into force in phases:

- **From 6 April 2026**: sole traders / landlords with qualifying income > £50,000.
- **From 6 April 2027**: > £30,000.
- Further phases TBD.

Once in MTD ITSA, affected taxpayers file **quarterly updates** plus a final declaration. The 31 January final deadline remains, but quarterly updates sit alongside at:
- Q1 update: 7 August
- Q2 update: 7 November
- Q3 update: 7 February
- Q4 update: 7 May

Most company directors won't be caught by MTD ITSA unless they also have sole-trader or landlord income above the thresholds. Flag it if the profile indicates other untaxed income sources.

## Common traps

- **Forgetting POA1 on top of the balancing payment** — users routinely underestimate the 31 January cash need.
- **Filing paper after 31 October** — paper late-filing penalty applies even if the online deadline hasn't passed.
- **Assuming "no tax owed" means no penalty** — the £100 penalty is for late *filing*, not for unpaid tax.
- **Treating director SA as optional** — HMRC's notice to file creates the obligation; ignoring it accrues penalties.

## Routing

When an SA deadline falls inside the 14-day window and the user wants to act, hand off to **self-assessment-filing** with the taxpayer's UTR, National Insurance number, and tax year as context. For partnerships, include the partnership UTR.
