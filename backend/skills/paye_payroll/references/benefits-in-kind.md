# Benefits in kind (P11D / P11D(b))

Benefits in kind (BIK) are non-cash perks given to employees — company car, medical insurance, loans, accommodation. Until Apr 2026 employers can report them either via **annual P11D** or by **payrolling** (see `payrolling-benefits.md`). This reference covers the P11D route.

## Deadlines

| Item | Deadline |
|------|----------|
| P11D (per employee) submitted to HMRC | 6 July following tax year end |
| P11D(b) (Class 1A return) submitted to HMRC | 6 July |
| Copy of P11D given to employee | 6 July |
| Class 1A NIC payment | **22 July (electronic)** / 19 July (post) |

Miss 6 July: £100 per 50 employees per month late. Miss 22 July payment: interest accrues plus potential penalties.

## Class 1A NIC rate

- 2024/25: **13.8%** on total taxable BIK value.
- **2025/26: 15%** on total taxable BIK value.

Class 1A is paid by the employer only — no employee equivalent. It applies to nearly all BIK except those also subject to Class 1 NIC (vouchers exchangeable for cash, readily convertible assets — those go through payroll as earnings).

## Categories on P11D

The P11D has sections A–N. The common ones for small employers:

### Section A — Assets transferred

Transferring ownership of an asset to an employee (giving them a laptop, not just lending it). Cash equivalent = market value at transfer.

### Section B — Payments made on behalf of employee

Settling a personal bill the employee was legally liable for — phone bill in their own name, personal travel, their own tax bill.

### Section C — Vouchers and credit cards

Vouchers (non-cash), credit cards used for personal expenses. Note: **vouchers exchangeable for cash** go through payroll as earnings (Class 1 NIC both sides), not P11D.

### Section D — Living accommodation

Employer-provided house/flat. Cash equivalent = higher of annual rental value or rent actually paid, plus an "additional charge" if property cost over £75,000:

```
Additional charge = (cost − £75,000) × HMRC official rate (2.25% for 2024/25, 3.75% for 2025/26)
```

Very specific exemptions (job-related accommodation: caretakers, live-in staff, ministers of religion).

### Section E — Mileage allowance payments

Mileage reimbursed **above** HMRC approved rates (45p/mile first 10,000 / 25p thereafter for cars and vans, 24p motorcycles, 20p bikes) is a BIK. Reimbursement **at or below** those rates is tax-free and not reported.

### Section F — Car and car fuel

The big one for most schemes.

**Car benefit** = list price × appropriate percentage.

Appropriate percentage depends on CO2 emissions and fuel type. For 2025/26:

- Zero-emission: 3% (was 2% in 2024/25; scheduled to rise to 7% in 2028/29).
- 1–50 g/km: based on electric-only range (from 5% for ≥130 miles to 14% for <30 miles).
- 51–54 g/km: 15%.
- 55 g/km and above: 16% base, +1% per 5 g/km up to a 37% cap.
- Diesel cars not meeting RDE2: add 4% (up to the 37% cap).

**Fuel benefit** (if the employer pays for private fuel) = £27,800 (2024/25) × appropriate percentage. 2025/26 figure confirmed in the Autumn Budget. If the employer only pays for business fuel and the employee reimburses private use, no fuel benefit arises.

### Section G — Vans

**Van benefit charge**: £3,960 (2024/25) / £4,020 (2025/26, provisional). Applies when the van is available for private use. Zero-emission vans: **£0 benefit** charge (indefinitely).

**Van fuel charge**: £757 (2024/25). Zero for zero-emission vans.

### Section H — Interest-free and low-interest loans

If the employer loans the employee money at below the official rate of interest (2.25% for 2024/25, 3.75% for 2025/26) and the balance exceeds **£10,000** at any point in the year, the benefit is the difference between interest at the official rate and interest actually charged.

Loans under £10,000 all year are exempt.

### Section I — Private medical treatment or insurance

BUPA, AXA PPP, etc. Cash equivalent = premium paid by employer.

### Section J — Qualifying relocation expenses

Qualifying relocation costs up to £8,000 per move are exempt. Anything above £8,000 or not qualifying is BIK.

### Section K — Services supplied

Professional services paid by employer for employee's personal use (legal fees for personal matters, tax advisor fees covering personal returns).

### Section L — Assets placed at employee's disposal

Employee has use of an asset (yacht, holiday home, furniture). Cash equivalent = annual value (20% of market value when first made available) plus running costs.

### Section M — Other items

Catch-all: subscriptions, non-exempt entertainment, other perks not elsewhere covered.

### Section N — Expenses payments

Expense payments made to the employee that aren't eligible for tax relief. Most genuine business expenses are exempt under the 2016 reimbursed expenses regime; this section is for everything that doesn't qualify.

## P11D submission

Per employee per tax year. Required for any director or employee who received BIK with a cash equivalent > £0 in that tax year.

**No P11D needed** if:
- Employee earned < £8,500 **and** isn't a director (lower-paid exemption, though rarely applicable now due to minimum wage pushing everyone above this).
- All their BIKs are payrolled (see `payrolling-benefits.md`).
- Benefit is fully exempt (e.g. trivial benefits under £50, employer-provided mobile phone).

## P11D(b) submission

One per employer per year. Summarises total BIK value across all employees and calculates the Class 1A NIC due. Submit by 6 July; pay by 22 July.

Structure:

```json
{
  "schemeReference": "<SCHEME_REF>",
  "accountsOfficeReference": "<ACCOUNTS_OFFICE_REF>",
  "taxYear": "2024-25",
  "totalBenefitsValue": 45000.00,
  "class1ANICDue": 6210.00,              // 13.8% of totalBenefitsValue for 2024/25
  "adjustmentsForPayrolledBenefits": 0,
  "adjustmentsFromPriorYear": 0
}
```

For 2025/26: multiply totalBenefitsValue by **15%** for Class 1A.

## Paying Class 1A

- Due by **22 July** (electronic) / 19 July (post) after the tax year end.
- Paid to the same PAYE collection account — reference is `<ACCOUNTS_OFFICE_REF>` + suffix **`<YY>13`** (e.g. `2513` for 2024/25 Class 1A paid in July 2025).
- The `13` suffix distinguishes Class 1A from normal monthly PAYE.

## Trivial benefits exemption

A benefit is exempt from P11D and Class 1A if all four conditions are met:

1. Cost per benefit ≤ **£50** (including VAT).
2. Not cash or a cash voucher.
3. Not a reward for performance or contractual entitlement.
4. For directors of **close companies**: annual cap of **£300** across all trivial benefits.

Classic examples: birthday flowers, Christmas hamper, small retirement gift. Keep evidence of cost — HMRC may challenge.

## Common mistakes

- **Missing the 22 July payment deadline**. Even if the P11D(b) was submitted on time, late payment accrues interest.
- **Forgetting to include Class 1A on the P11D(b) total**. Each line BIK adds to the cash equivalent; total times Class 1A rate gives the liability.
- **Reporting payrolled benefits on P11D**. They're already taxed through payroll — don't double-count. They still appear on **P11D(b)** for Class 1A though.
- **Treating a company car as Class 1**. Cars are Class 1A; Class 1 applies only to cash or readily convertible assets.
- **Missing a director's car benefit** because "it's mostly for business". Any private availability → benefit. The only way to avoid is a rigorously enforced no-private-use policy with evidence (mileage logs, written declaration, parked at the workplace overnight).
