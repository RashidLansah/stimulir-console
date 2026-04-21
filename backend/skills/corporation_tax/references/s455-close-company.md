# s455 close company loans to participators (CT600A)

A close company lending money (or extending credit) to a participator generates a **s455 tax charge** — 33.75% of the loan balance outstanding 9 months and 1 day after AP end. It's filed on CT600A. The tax is **refundable** when the loan is repaid, written off, or released: it's a timing levy, not a permanent cost.

Re-read the "s455 loans are a timing charge, not a real cost" section in SKILL.md before explaining the charge to the user — this is the point that consistently causes panic when it shouldn't.

## The core concept

A **close company** is broadly a UK-resident company controlled by 5 or fewer participators, or by participators who are directors, regardless of number. Most owner-managed limited companies are close companies.

A **participator** is someone with a financial interest — a shareholder, a voting member, a loan creditor (in some cases), and connected parties (spouse, civil partner, children, close relatives, trusts they're beneficiaries of).

When a close company makes a **loan** or **advances credit** to a participator (or an associate), s455 applies to the balance still outstanding 9m+1d after AP end.

**Common trigger scenarios:**
- Director takes money from the company as a loan (not salary, not dividend) intending to repay later.
- Director's loan account overdrawn at AP end (the account sits on the balance sheet as a debtor).
- Company lends to a family member of a director/shareholder.
- Goods/services supplied to a participator on extended credit (beyond normal commercial terms).

## The charge — rate, base, timing

**Rate: 33.75%** (since April 2022, up from 32.5%). This matches the higher-rate dividend tax rate by design — a loan isn't disguised remuneration with a lower tax rate than a dividend would have been.

**Base**: loan balance outstanding **9 months + 1 day after AP end**. Balances cleared before that date don't trigger the charge.

**Timing**: CT600A captures the charge in the AP the loan was **made**. The s455 tax itself is due at the same time as the CT for that AP (9m+1d after AP end). So for an AP ending 31 Mar 2025:
- Loan outstanding on 1 Jan 2026 (= 31 Mar 2025 + 9m+1d) triggers s455.
- The s455 tax is payable by 1 Jan 2026.
- CT600 including CT600A is filed by 31 Mar 2026.

## Box-by-box CT600A walkthrough

CT600A has multiple parts; the core (Part 1) captures the current AP's new loans.

**Part 1 — Loans made during the AP outstanding at AP end:**

| Box | Field | Notes |
|-----|-------|-------|
| A1 | Name of participator | Full legal name. |
| A2 | Description of loan | Brief — "director's loan account", "advance to shareholder". |
| A3 | Date loan made | First advance in the AP. |
| A4 | Amount outstanding at AP end | Net balance. |
| A5 | Amount of A4 repaid / released / written off within 9m of AP end | Subtract from A4. |
| A6 | Amount of A4 repaid / released / written off outside 9m window but within 12m | Specific anti-bed-and-breakfasting rules apply. |
| A7 | Net amount chargeable | A4 − A5 − A6 (subject to anti-avoidance). |

**Box A8 on Part 1:** Total s455 tax due = **33.75%** × sum of A7 amounts.

**Part 2 — Relief for loans from earlier APs now repaid/released:**

| Box | Field | Notes |
|-----|-------|-------|
| B1-B5 | Details of prior loans now repaid | Original AP, loan amount, repayment amount, date. |
| B6 | Relief available | 33.75% × repayment amount. |

**Part 3 — Summary:**

| Box | Field | Notes |
|-----|-------|-------|
| C1 | Total tax under Part 1 | Box A8. |
| C2 | Total relief claimed under Part 2 | Box B6. |
| C3 | Net s455 tax | C1 − C2. Feeds box 515 on CT600. |

## The s458 / s458 relief — getting the tax back

When a loan from a previous AP is repaid, released, or written off, the company claims **s458 relief** — a refund of the s455 tax paid on that loan. Mechanics:

- Claimed on the **CT600A of the AP in which repayment happens**, Part 2 (box B1-B6).
- Feeds box 520 on CT600 (relief) or generates a repayment.
- **Timing quirk**: relief is given **9 months and 1 day after the AP of repayment**, not immediately. Filed now, relief effective ~9m later, then refund issued.

**Worked example:**

- AP 2023/24 (31 Mar 2024 year end): director takes £50,000 loan, outstanding at year end.
- s455 charge: £50,000 × 33.75% = £16,875. Payable by 1 Jan 2025.
- AP 2024/25: director repays £50,000 in July 2024 (within 9m of 2023/24 AP end → would actually reduce the s455 charge on the 2023/24 CT600A, not trigger 2024/25 relief).
- If instead repayment is in December 2024 (after 1 Jan 2025, in the 2024/25 AP):
  - s455 already paid on 1 Jan 2025.
  - On CT600A of 2024/25, claim s458 relief £16,875.
  - Relief given 1 Jan 2026 (= 2024/25 AP end + 9m+1d).
  - HMRC refunds the £16,875 (with interest from the relief date).

So a loan made and repaid within a normal cycle still costs the company £16,875 of cash for ~12-18 months. That's the timing cost.

## Bed and breakfasting — the 30-day rule

Anti-avoidance rules prevent participators from "repaying" a loan temporarily (e.g. repaying on 30 Dec, re-borrowing on 2 Jan) to sidestep the 9m+1d test.

Two rules:

1. **30-day rule**: if a loan of £5,000 or more is repaid and the participator borrows £5,000 or more within 30 days, the two are matched — the repayment doesn't reduce the s455 base.

2. **Arrangements rule** (broader): if at the time of repayment there are arrangements in place to re-borrow, the repayment is ignored regardless of the 30-day timing.

Legitimate repayment with no intent to re-borrow is fine. Planning to "cycle" is expressly caught.

## Benefits in kind — separate to s455

A loan to a director, *even if it triggers s455*, is also a taxable **benefit in kind** on the director personally if:

- The outstanding balance (aggregate across all loans in the year) exceeds £10,000 at any point.
- The interest charged is below HMRC's **official rate** (currently 2.25% — check latest).

The BIK is the difference between official rate interest and actual interest paid, reported on a P11D for the director. This is an employment-tax consequence of the loan; it's outside the CT600 but sits alongside in the same fact pattern. Flag it for the user separately.

## Loans legally "released" or "written off"

If the company writes off the loan (i.e. stops expecting repayment), s455 becomes recoverable under s458. However, for the director personally, the written-off amount is treated as **income** (specifically, as earnings if an employee, or as a distribution if a shareholder). Taxable at the individual's marginal rate plus NI where applicable.

So "just write it off" to eliminate s455 creates an individual income tax liability. Usually not a good deal for owner-managers.

## What doesn't trigger s455

- Loans **not outstanding** 9m+1d after AP end. Repay before then → no charge.
- Loans **below £15,000** to employees who are not directors (de minimis for small employee loans, provided terms are normal commercial).
- Trade credit in the ordinary course of business.
- Loans for full market consideration that are genuinely commercial (rare in owner-manager contexts).

## Practical workflow for CT600A

1. **Ask the user about director's loan account balance** at AP end. Overdrawn (director owes company) = potential s455. In credit (company owes director) = no s455.
2. **Ask whether any repayment happened** between AP end and 9m+1d. If yes, reduce the s455 base accordingly.
3. **Check the 30-day / arrangements rules** if repayment pattern looks cyclical.
4. **Calculate charge**: 33.75% of net outstanding at 9m+1d.
5. **Check prior APs** for any now-repaid loans that qualify for s458 relief.
6. **Populate CT600A** Parts 1-3.
7. **Include s455 in payment schedule** — it's payable alongside CT at 9m+1d.
8. **Flag the BIK** to the user if the loan is to an employee/director and exceeded £10,000.

## Common mistakes

- **Ignoring the loan as "just a balance sheet thing"**. HMRC cross-references. The director's loan account in the accounts is the audit trail.
- **Assuming repayment via declared dividend cancels s455**. It doesn't automatically — depends on timing and documentation. Dividends must be validly declared (board minutes, dividend vouchers) and the s455 charge is only relieved from the date of the crediting entry against the loan account.
- **Forgetting to include a spouse's loan**. Connected parties count.
- **Netting debit and credit loan accounts across multiple directors**. Each director is a separate participator; you cannot net director A's overdrawn loan against director B's credit balance.
- **Missing the 30-day rule in cyclical repayments**.
- **Not claiming s458 relief** when loans from prior APs are repaid. It's not automatic — the CT600A for the repayment AP has to include the Part 2 claim.
