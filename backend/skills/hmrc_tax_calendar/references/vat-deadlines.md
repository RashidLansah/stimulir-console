# VAT deadlines

VAT under Making Tax Digital (MTD) is the most stagger-dependent obligation in the calendar. Get the stagger right and everything else falls out of it.

## Stagger groups

HMRC assigns each VAT-registered business to a stagger group at registration. The company does not choose. The stagger determines which three months form each quarter.

| Stagger | Quarter-end months | Quarter 1 | Quarter 2 | Quarter 3 | Quarter 4 |
|---------|--------------------|-----------|-----------|-----------|-----------|
| 1 | Mar / Jun / Sep / Dec | 31 Mar | 30 Jun | 30 Sep | 31 Dec |
| 2 | Apr / Jul / Oct / Jan | 30 Apr | 31 Jul | 31 Oct | 31 Jan |
| 3 | May / Aug / Nov / Feb | 31 May | 31 Aug | 30 Nov | 28/29 Feb |
| Non-standard | Custom (e.g. trading-year aligned) | Per HMRC letter | — | — | — |
| Monthly | End of every calendar month | — | — | — | — |

If the user doesn't know their stagger, they can confirm in two places:
1. **HMRC VAT online account** — the "Payments and returns" page shows the next period end.
2. **Most recent VAT return** — the period covered is on the return PDF and in any MTD-bridging software.

## Filing + payment deadline rule

For every VAT period (quarterly or monthly):

- **Return + payment due: 1 calendar month + 7 days after the period end.**

Examples for stagger 1 (Mar/Jun/Sep/Dec):

| Period end | Return + payment due |
|------------|----------------------|
| 31 March | 7 May |
| 30 June | 7 August |
| 30 September | 7 November |
| 31 December | 7 February |

For stagger 2 (Apr/Jul/Oct/Jan):

| Period end | Return + payment due |
|------------|----------------------|
| 30 April | 7 June |
| 31 July | 7 September |
| 31 October | 7 December |
| 31 January | 7 March |

For stagger 3 (May/Aug/Nov/Feb):

| Period end | Return + payment due |
|------------|----------------------|
| 31 May | 7 July |
| 31 August | 7 October |
| 30 November | 7 January |
| 28/29 February | 7 April |

Same rule applies for monthly filers — return + payment due 1 month + 7 days after the period end.

## Payment method note

The 1 month + 7 days rule applies when paying by **Direct Debit, Faster Payments, BACS, or CHAPS** — all electronic. If paying by cheque (essentially no one does this anymore), HMRC must *receive* cleared funds by the deadline, and cheque clearance is not guaranteed — add 3 working days.

Direct Debit payers: HMRC collects **3 working days after the return deadline**, so the effective cash-out date is ~10 days after the quarter end.

## Annual accounting scheme

Optional scheme for businesses with turnover ≤ £1.35m. Instead of quarterly returns, one annual return plus interim payments on account.

**Payments on account:**
- **Monthly** — 9 payments at months 4–12 of the accounting year, each 10% of the previous year's liability. Balancing payment + return due 2 months after year end.
- **Quarterly** — 3 payments in months 4, 7, and 10, each 25% of the previous year's liability. Balancing payment + return due 2 months after year end.

**Deadline rule:**
- Interim payments: last working day of the relevant month.
- Return + balancing payment: **2 months after the accounting year end** (not 1 month + 7 days — the annual scheme uses a different rule).

Worth flagging when a user asks about annual-scheme timing — the +2-month rule is a trap for anyone used to standard quarterly cadence.

## Monthly VAT

A business can apply for monthly returns (common when repeatedly in a repayment position — e.g. an exporter). Same 1 month + 7 days rule applies. Generates 12 filing events per year — make sure reminders are routed appropriately and not drowning the user.

## MTD signup and digital record-keeping

Every VAT-registered business (regardless of turnover) must:
- Keep digital records.
- File via MTD-compatible software.
- Have signed up for MTD for VAT.

Being registered for VAT does **not** automatically mean signed up for MTD. If the user has a VAT number but says "I file via the old gateway", they are likely non-compliant — route to the VAT filing skill to verify MTD enrolment before the next return.

## Surcharges and penalties (current regime)

Under the points-based regime (in force from Jan 2023):
- **Late submission**: 1 point per late return. At threshold (4 points for quarterly, 5 for monthly, 2 for annual), £200 penalty plus £200 per subsequent late return until a clean period resets.
- **Late payment**: no penalty if paid within 15 days of deadline; 2% charge for days 16–30; 4% per annum daily interest from day 31. Additional 4% per annum interest on the overdue tax from day 1.

Points expire after a compliance period (typically 24 months) of perfect filing.

## When deadlines shift

- **Weekend/bank holiday**: if the 7th (the day of filing/payment) falls on a weekend or bank holiday, HMRC treats the *next working day* as the effective deadline for submission, but payments must still clear by the 7th. Calendar projections should show the calendar date, not the working-day shifted date, and flag the weekend overlap in the warning.
- **Stagger change**: if the user has recently applied to change stagger, projections for the next 2 quarters will be uncertain. Ask the user for the confirmation letter from HMRC before committing to a calendar.

## Routing

When a VAT return deadline falls inside the 14-day window and the user wants to act, hand off to **vat-mtd-filing** with `<VAT_NUMBER>`, stagger, and period-end date as context.
