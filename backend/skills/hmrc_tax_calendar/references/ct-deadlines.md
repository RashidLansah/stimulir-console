# Corporation Tax deadlines

Corporation Tax has two separate deadlines that people reliably confuse, plus an instalment regime that kicks in when profits scale. Accounts filing at Companies House shares the same timing anchor (the ARD) but has its own separate deadline and penalty regime.

## The accounting period (AP)

A CT accounting period cannot exceed 12 months. It is normally aligned with the company's ARD — so an ARD of 31 March produces APs of 1 April to 31 March each year.

**First AP after incorporation** is usually not a clean 12 months. If a company incorporates on 14 June and sets ARD to 31 March, the first set of statutory accounts spans 14 June to 31 March the following year — and HMRC splits that into **two CT accounting periods**: the first 365 days, and the remainder. Two CT600s are needed for the first year.

**Changing the ARD** (via Companies House form AA01) shifts both the accounts deadline and the next CT AP. The skill should ask for the current ARD and ignore any remembered historical ARD after an AA01.

## The two CT deadlines

### CT payment: 9 months and 1 day after AP end

Examples (AP ending 31 March):

| AP end | CT payment due |
|--------|----------------|
| 31 March 2025 | 1 January 2026 |
| 31 March 2026 | 1 January 2027 |

Examples (AP ending 31 December):

| AP end | CT payment due |
|--------|----------------|
| 31 December 2025 | 1 October 2026 |
| 31 December 2026 | 1 October 2027 |

Interest runs from this date if unpaid — HMRC's late-payment interest rate is reset quarterly and has recently been Bank of England base + 2.5%.

### CT return (CT600): 12 months after AP end

Examples (AP ending 31 March):

| AP end | CT600 due |
|--------|-----------|
| 31 March 2025 | 31 March 2026 |
| 31 March 2026 | 31 March 2027 |

The CT600 bundle contains:
- CT600 form itself.
- iXBRL-tagged statutory accounts.
- iXBRL-tagged CT computations.
- Any supporting schedules (R&D claim CT600L, losses, group relief, etc.).

**Filing without iXBRL tagging is a hard rejection.** HMRC's system won't accept a plain PDF.

## Separate but parallel: Companies House accounts

- **Deadline**: **9 months after the ARD** for a private limited company. (Public companies: 6 months.)
- **First accounts after incorporation**: 21 months after incorporation, or 3 months after the ARD, whichever is later.
- **Late-filing penalties (civil, escalating)**:
  - Up to 1 month late: £150
  - 1 to 3 months late: £375
  - 3 to 6 months late: £750
  - More than 6 months late: £1,500
  - Doubled if the company was also late the previous year.
- **Criminal liability**: directors can be personally liable for failing to file; persistent failure can lead to director disqualification and the company being struck off.

The accounts deadline is a separate event from both the CT payment and the CT return — three distinct dates from one AP:

| AP / ARD end | Accounts (Companies House) | CT payment (HMRC) | CT600 (HMRC) |
|--------------|----------------------------|-------------------|--------------|
| 31 March 2025 | 31 December 2025 | 1 January 2026 | 31 March 2026 |

The calendar should surface all three separately — never collapse them.

## Quarterly instalments — "large" companies

Companies with **taxable profits > £1.5 million** (augmented, and reduced pro rata for short APs and by the number of related 51% group companies) must pay CT in quarterly instalments instead of a single 9m+1d payment.

Instalment dates for a 12-month AP, large regime:

- Months 7, 10, 13, 16 from the start of the AP (i.e. the first two fall *inside* the AP, the last two fall after).
- Each instalment is a quarter of the estimated liability.

Example (AP 1 April 2025 to 31 March 2026):

| Instalment | Due date |
|-----------|----------|
| 1st | 14 October 2025 |
| 2nd | 14 January 2026 |
| 3rd | 14 April 2026 |
| 4th | 14 July 2026 |

(Exact rule: 14th day of months 7, 10, 13, 16 from the start of the AP.)

## "Very large" companies

Companies with **taxable profits > £20 million** (again, augmented and pro rata'd for group) pay instalments starting earlier:

- Months 3, 6, 9, 12 from the start of the AP — all instalments fall inside the AP itself.

Example (AP 1 April 2025 to 31 March 2026):

| Instalment | Due date |
|-----------|----------|
| 1st | 14 June 2025 |
| 2nd | 14 September 2025 |
| 3rd | 14 December 2025 |
| 4th | 14 March 2026 |

(14th day of months 3, 6, 9, 12 from AP start.)

## The £1.5 million watch list

The £1.5 million threshold is **reduced pro rata** by the number of related 51% group companies — so a 2-company group with £800,000 profits in each crosses the threshold.

Flag any company whose most recent reported profit is within 20% of £1.5m ÷ (number of related 51% companies). They're in the zone where instalments could kick in unexpectedly, and the consequence of missing instalment 1 is cash-flow-level painful.

There's also a **first-time threshold crossing** rule — a company is not liable for instalments in the year it first crosses £1.5m if profits were <£10m in that year (the "one-year grace"). But the next year it is liable immediately.

## R&D claim deadline

Separate but CT-adjacent. R&D tax relief claims must be made within **2 years of the end of the AP** they relate to. After that window, the claim is lost. Flag in the calendar when an AP is ~18 months past its end and no R&D CT600L has been filed, if the company has an R&D indicator.

## Common traps

- **Collapsing payment and return into one "CT deadline"** — they are separate. Pay first, file second.
- **Assuming first-year CT aligns to first Companies House accounts** — often the first accounts span >12 months and are split into two CT APs.
- **Missing instalment 1** — a scaling business often crosses £1.5m quietly. The first sign is an HMRC letter demanding the first instalment weeks or months after it was due, with interest.
- **Forgetting iXBRL tagging** — CT600s without iXBRL accounts and computations are rejected.
- **Reading "9 months" as "9 months and 0 days"** for the payment — it's 9 months and **1 day**. Small, but it's the difference between on-time and 1 day late.

## Routing

- CT600 filing + iXBRL tagging: hand off to **ct600-filing** with `<UTR>`, AP start, AP end.
- Statutory accounts filing at Companies House: hand off to **companies-house-filing** (accounts route).
- Any instalment calculation or R&D claim: out of scope — route to a tax adviser.
