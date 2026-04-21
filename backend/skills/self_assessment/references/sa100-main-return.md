# SA100 main return — sections and supplementary pages

The SA100 is the core individual Self Assessment return. It has a fixed "main form" section set plus a decision tree of supplementary pages (SA101–SA110) triggered by the taxpayer's income sources. This reference maps each income type to the right section and page.

Re-read the "Core workflow" and "Approval gate before submit" sections in `SKILL.md` before filing.

## Entry page — identification

Always required on SA100:

- **Full name** and **UTR** (`<UTR>` — 10 digits, sometimes shown as `1234567890` or `12345 67890`)
- **NINO** (`<NINO>` — format `AB123456C`)
- **Tax year** (e.g. `2024-25` = 6 April 2024 to 5 April 2025)
- **Address** at 5 April of the tax year
- **Date of birth**
- **Marriage allowance** status (transferor or recipient — £1,260 transferable when eligible)
- **Student loan** plan type if applicable (Plan 1, Plan 2, Plan 4, Postgraduate)

## Tick-box section — which pages apply

The main SA100 page asks the taxpayer to tick every income source that applies. Each tick triggers a supplementary page:

| Source | Supplementary page | Notes |
|--------|--------------------|-------|
| Employment or directorship | SA102 | One page per employment/role |
| Self-employment, turnover <£90k | SA103S | Short version |
| Self-employment, turnover ≥£90k or complex | SA103F | Full version |
| Partnership income | SA104S or SA104F | Short if partnership is trading only, full otherwise |
| UK property (rental) | SA105 | Includes FHL, rent-a-room |
| Foreign income | SA106 | Dividends, interest, pensions, property abroad |
| Trust income / estate income | SA107 | Beneficiary only; trustees use SA900 |
| Capital gains | SA108 | Also note 60-day rule for residential property |
| Not UK resident / non-dom / remittance basis | SA109 | Replaced by FIG regime from 2025/26 |
| Additional information (share schemes, other reliefs) | SA101 | Less common |

## Sections filled on the main SA100 itself (no supplementary page)

Even without any SA1xx, SA100 has dedicated boxes for:

### Interest and dividends from UK banks and companies

- **Untaxed UK interest** (banks, building societies, NS&I)
- **Taxed UK interest** — rare now that banks pay gross
- **UK dividends** — gross amount received, no dividend tax credit since 2016
- **Other dividends** — authorised unit trusts, OEICs, stock dividends

Enter in pounds and pence. The system applies the Personal Savings Allowance (PSA) and Dividend Allowance automatically; do not pre-net them.

### UK pensions, annuities and state benefits

- **State Pension** — taxable even though paid gross
- **Other UK pensions** — with tax deducted shown separately
- **Taxable state benefits** — Jobseeker's Allowance, Carer's Allowance, Bereavement Allowance, Incapacity Benefit (but **not** Universal Credit, PIP, DLA, Child Benefit)

### Charitable giving

- **Gift Aid donations** — total eligible donations in the year
- **One-year carry-back** — donations in the next tax year that the taxpayer elects to treat as made in this year (useful for higher-rate relief when crossing a threshold)
- **Non-cash gifts** — shares, securities, land

Higher-rate and additional-rate relief on Gift Aid is calculated automatically based on total income.

### Student loan repayments

Plan type is declared on entry. If the taxpayer is already repaying via PAYE, the system reconciles.

### High Income Child Benefit Charge (HICBC)

Triggered when the taxpayer (or partner) has **adjusted net income > £60,000** (2024/25 threshold, raised from £50,000) and either receives Child Benefit. Taper: 1% of Child Benefit per £200 of income over £60,000 — **fully clawed back at £80,000**. Enter the Child Benefit amount received.

### Pension contributions (personal)

- **Relief at source contributions** — already net of basic rate; SA calculates higher-rate extension of the basic-rate band.
- **Net pay contributions** — already deducted from gross salary via employer; no SA adjustment needed.
- **Retirement annuity contracts / personal contributions gross** — enter gross.

Annual Allowance for 2024/25 and 2025/26 is **£60,000**, tapered for high earners (adjusted income over £260,000, down to a £10,000 floor). Unused allowance from the previous 3 years can be carried forward.

### Other reliefs and deductions

- **Maintenance payments** — only for those born before 6 April 1935
- **Subscriptions** — allowable trade-body subscriptions
- **Seafarers' Earnings Deduction** — if applicable
- **EIS / SEIS / VCT / SITR** — carried on SA101

### Any other income

Catch-all: casual earnings, competition winnings (over £12,570), misc income. Flag to the user if they're unsure whether something belongs here.

## Order of operations for a mixed return

If a taxpayer has several income sources, fill supplementary pages first, then the main SA100 boxes, then trigger the calculation:

1. SA102 for each employment
2. SA103S/F for self-employment
3. SA104 for partnership share (the partnership itself files SA800 separately)
4. SA105 for rental
5. SA106 for foreign
6. SA107 for trust income
7. SA108 for CGT
8. SA109 for non-residence / FIG claim
9. Main SA100 — dividends, interest, pensions, Gift Aid, HICBC
10. SA101 — only if the taxpayer has anything in its scope
11. Trigger calculation → SA110 is produced automatically

Confirm the combination with the user before the approval gate.

## Mapping to API endpoints

Detailed in `references/api-walkthrough.md`, but at a glance each section maps to a dedicated `POST` endpoint:

| Section | Endpoint family |
|---------|-----------------|
| Employment | `/individuals/employments-income/...` |
| Self-employment | `/individuals/business-source-adjustable-summary/...` |
| Property | `/individuals/property-business/...` |
| Dividends & savings | `/individuals/dividends-income/...`, `/individuals/savings-income/...` |
| Foreign | `/individuals/foreign-income/...` |
| CGT | `/individuals/disposals-income/...` |
| Charitable giving | `/individuals/charges/...` |
| Pensions | `/individuals/reliefs/pensions-contributions/...` |

After all sections are submitted, trigger a calculation and retrieve SA110.

## Common gotchas

- **Director with dividend-only income** still needs SA102 if they're paid a salary (even £1).
- **Joint rental income** — each co-owner files their share on their own SA105. Default 50/50 for spouses; file Form 17 with HMRC to vary.
- **Multiple employments in one year** — one SA102 per employment. Don't combine.
- **PAYE coded-out debt** — if the taxpayer asked HMRC to collect a prior-year SA balance through PAYE, check the coding to avoid double-paying.
- **Dividends from own limited company** — declared on the same dividend boxes as any other UK dividend. No special treatment.
