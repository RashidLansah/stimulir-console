# Director return — salary plus dividends

The most common director case: a sole director / owner-manager of a small limited company paying themselves a modest salary (to preserve NI credits) and topping up with dividends. This is the classic **Low Salary, High Dividend (LSHD)** structure.

Re-read the "Approval gate before submit" section in `SKILL.md` before filing.

## Forms required

- **SA100** — main return, with the UK dividend boxes populated
- **SA102** — one page per directorship (even if salary is £1)
- **SA108** — only if the director disposed of shares (including own-company share buy-back or exit)
- **SA101** — only if share-scheme options are in play (EMI exercise, non-tax-advantaged options)

Class 1 NI is deducted at source via PAYE — the director does **not** pay Class 2 or Class 4 NI on their directorship unless they also have self-employed income.

## Typical LSHD structure (2024/25 and 2025/26)

| Item | 2024/25 | 2025/26 | Why |
|------|---------|---------|-----|
| Salary | £12,570 | £12,570 | Uses the full Personal Allowance; no employee NI (employer NI secondary threshold £9,100 — a small employer NI cost is triggered but offset by the Employment Allowance if eligible). |
| Salary (alt) | £9,100 | £5,000 | Matches the secondary threshold exactly — zero employer NI. From 2025/26 the secondary threshold drops to £5,000, making £5k a common choice to avoid employer NI entirely. |
| Dividends to basic-rate band top | up to £37,700 | up to £37,700 | Basic-rate dividend tax is 8.75%. |
| Dividends taxed at higher rate | 33.75% | 33.75% | On amounts pushing into the £50,270–£125,140 band. |
| Dividends taxed at additional rate | 39.35% | 39.35% | On amounts above £125,140. |
| Dividend Allowance | £500 | £500 | First £500 of dividends taxed at 0% (uses allowance, doesn't reduce the band). |

**Warning on the "alt" salary**: paying below the Lower Earnings Limit (£6,396 for 2024/25; £6,500 expected for 2025/26) means the director does **not** earn a NI credit for state pension purposes. Most directors stay at least at the LEL for this reason.

## Filling SA102 — employment

For each directorship, on SA102 enter:

- **Employer's name and PAYE reference** (from the company's own payroll)
- **Employment start/end dates** (if mid-year appointment or resignation)
- **Tick "director" box**
- **Gross pay** — from P60
- **Tax deducted** — from P60
- **Benefits in kind (BIK)** — from P11D:
  - Company car (taxable BIK based on list price × CO2 %)
  - Private medical insurance
  - Interest-free loan over £10,000 — beneficial loan charge
  - Accommodation, fuel, other BIK
- **Taxable expenses payments** — only if the company paid non-business expenses
- **Expenses claims** — travel, professional subscriptions, homeworking

For a standard director who took a £12,570 salary with no BIK, SA102 is minimal: employer name, PAYE ref, gross pay £12,570, tax deducted £0.

## Filling SA100 — dividend boxes

On the main SA100, under "Interest and dividends from UK banks, building societies, etc.":

- **UK dividends** — gross amount (dividends are paid gross; no tax credit since 2016)
- **Other dividends** — authorised unit trusts, OEICs, stock dividends (rarely relevant for a closely-held company director)

Enter the **sum of all dividend vouchers** from the year. The company should issue a dividend voucher for every declaration — keep them as evidence. Do not include undeclared directors' loan withdrawals here; those are treated separately (s455 charge on the company side, potential income tax under the loan-relationship rules if written off).

## Interaction with HICBC

If the director receives Child Benefit (or their partner does) and **adjusted net income > £60,000**, the High Income Child Benefit Charge applies. For the LSHD structure, dividends push adjusted net income up quickly — be alert for the charge even when salary looks modest.

Tapered 1% per £200 over £60,000; fully clawed back at £80,000 (2024/25 threshold — raised from £50,000/£60,000 from 6 April 2024).

## Pension contributions as a tax-planning lever

Personal pension contributions extend the basic-rate band by the gross contribution amount. For a director whose dividends straddle the £50,270 threshold, a pension contribution can:

- Recover tapered Personal Allowance (if adjusted net income is £100k–£125,140).
- Push dividend income back into the basic-rate band (8.75% instead of 33.75%).

**Employer (company) pension contributions** are usually more efficient — they're corporation tax deductible and don't count against the director's personal relevant earnings (which are often low under LSHD). This is outside the SA return itself but flag it to the user when the return shows a large higher-rate dividend charge.

## Share scheme exercises — SA101

If the director exercised options in the year:

- **EMI options** — usually no income tax on exercise (held > the qualifying period, exercise price ≥ market value at grant). CGT on disposal uses the exercise price as base cost.
- **Non-tax-advantaged options** — income tax on (market value at exercise − exercise price) × number of shares. Report on SA101.
- **Growth shares** — if acquired at "unrestricted market value", no income tax; only CGT on disposal.

## Non-resident directors

Directors who are non-UK resident but hold UK-company directorships have a specific gotcha: fees for UK directorship duties are **UK-source** regardless of where the board meetings are held. These fees are taxable under SA (usually via SA102 + SA109 for the non-residence claim).

Double tax relief via the relevant treaty may reduce or eliminate the UK charge — but the return still needs to be filed. See `references/non-resident-domicile.md`.

## Approval gate — what the summary looks like for a typical director

For a sole director with £12,570 salary and £40,000 dividends in 2024/25:

| Item | Amount |
|------|--------|
| Salary (SA102) | £12,570 |
| UK dividends (SA100) | £40,000 |
| Total income | £52,570 |
| Personal Allowance | £12,570 |
| Dividend Allowance (0%) | £500 |
| Dividends at 8.75% (basic rate band remainder) | £37,200 × 8.75% = £3,255.00 |
| Dividends at 33.75% (higher rate) | £2,300 × 33.75% = £776.25 |
| Total tax due | £4,031.25 |
| Payments on account for 2025/26 | 2 × £2,015.62 |
| Due 31 Jan 2026 | £4,031.25 + £2,015.62 = **£6,046.87** |
| Due 31 Jul 2026 | **£2,015.63** |

Always present numbers like this before calling final declaration. POA apply because the liability exceeds £1,000 and less than 80% was deducted at source.

## Common director-return mistakes to catch

- **Forgetting SA102** because the director thinks "I'm not really employed". Directorship is an office; SA102 is required.
- **Double-counting dividends** by including both the dividend voucher amount and a separate gross-up. Since April 2016 dividends are paid gross — no tax credit.
- **Missing directors' loan write-offs** — if the company has written off a loan to the director, the amount is treated as a distribution and is taxable as a dividend.
- **Ignoring BIK** — the director's P11D benefits are often overlooked, especially beneficial loan interest on an overdrawn loan account.
- **Wrong split between salary and dividends** when partner is also a shareholder — each shareholder's dividends are their own income, regardless of who earned the revenue.
