# Deduction rates (0% / 20% / 30%) and gross payment status

The three possible CIS deduction rates come out of subcontractor verification (see `subcontractor-verification.md`). This reference explains **what each rate means, who qualifies, and how gross payment status is won and lost.**

## The three rates

| Rate | Label | Who gets it | Applied to |
|---|---|---|---|
| **0%** | Gross payment status (GPS) | Subcontractors who pass HMRC's three tests: business, turnover, compliance | Nothing deducted — full labour paid |
| **20%** | Standard / net registered | Subcontractors registered with HMRC for CIS but not holding GPS | Labour element only (materials excluded) |
| **30%** | Higher / unregistered / unmatched | Subcontractors not registered for CIS, or where the verification call failed to match HMRC's records | Labour element only |

Materials are **always** excluded from the deduction base, regardless of rate.

## Gross payment status — the three tests

HMRC runs these at initial application and again every year at the Tax Treatment Qualification Test (TTQT).

### 1. Business test

The subcontractor must:

- Carry on a business in the UK that consists of or includes construction operations.
- Run it largely through a bank account (cash-in-hand operations fail).

Evidence HMRC looks at: business bank account statements, business records, invoices on headed paper, appearance on construction procurement.

### 2. Turnover test

Net construction turnover (excluding VAT and **excluding materials**) over the last 12 months must meet:

| Entity | Threshold |
|---|---|
| Sole trader | £30,000 |
| Partnership | £30,000 × number of partners, OR £200,000 total |
| Company | £30,000 × number of relevant persons (directors + shareholders ≥ 5%), OR £200,000 total |

Note: the £100k/company figure in casual references is a simplification of the £30k-per-relevant-person rule. Always compute with HMRC's actual formula.

### 3. Compliance test

Over the last 12 months, the subcontractor and any relevant persons must have:

- Filed all tax returns on time (SA, CT, PAYE, VAT, previous CIS).
- Paid all tax owed on time.
- Made all CIS monthly returns (if also operating as a contractor).

**Minor lapses are allowed** under HMRC's tolerance (e.g. one return filed up to 28 days late, total late-paid tax under £100) — the exact tolerances are published in CIS guidance and change periodically.

## Winning GPS — the application

Subcontractor applies to HMRC (form **CIS(GROSS)** for individuals, or the equivalent via their CT account for companies). HMRC runs the three tests and responds:

- **Approved** — tax treatment changes to `gross` on the CIS register. Contractors who verify from that point get `taxTreatment: "gross"`.
- **Refused** — subcontractor stays at 20% (or moves to 20% from 30% if they weren't previously registered at all). HMRC states which test failed and for how long before re-application.

**Important:** GPS only applies **after** HMRC's register updates. Until then, even if the subcontractor tells the contractor "I got gross status yesterday", verification will still return `netStandard` — deduct 20% until the verification flips to `gross`. Re-verify periodically after the subcontractor reports approval.

## Losing GPS — TTQT and review

HMRC runs the annual TTQT roughly on the anniversary of GPS being granted. If any of the three tests now fail, HMRC writes to the subcontractor giving **90 days' notice** before status drops to 20%.

- During the 90 days, contractors still verify as `gross`.
- After the drop date, verification flips to `netStandard` — 20% from that point.

The subcontractor can appeal and request a reasonable-excuse review. Contractors should re-verify whenever they're told a review is in flight — verification is the source of truth, not the subcontractor's description of their own status.

## Mid-year rate changes

Rates can change **between** the contractor's verification and the CIS300:

- Verification in Jan returned `gross`.
- In Feb, HMRC drops the subcontractor to `netStandard`.
- In Mar, the contractor pays them.
- The contractor's stored verification still says `gross` from Jan — but by Mar the correct rate is 20%.

Mitigation: re-verify at least every **12 months**, even if the subcontractor has been paid continuously. The stored verification ref is valid for the life of the engagement *only if* the rate hasn't changed on HMRC's side. When in doubt, re-verify.

## Calculation mechanics

For any verified subcontractor at rate **r**:

```
labour_element = gross − materials
deduction      = round(labour_element × r, 2)
net_paid       = gross − deduction
```

Rounding: 2 decimal places, half-away-from-zero (standard rounding). HMRC's CIS API accepts the amounts pre-rounded by the contractor.

Example — `<SUB_A>` at 20%, gross £4,800.00, materials £800.00:

- Labour element = 4,800.00 − 800.00 = £4,000.00
- Deduction = 4,000.00 × 0.20 = **£800.00**
- Net paid = 4,800.00 − 800.00 = £4,000.00

Example — `<SUB_B>` at 30%, gross £1,500.00, materials £0.00:

- Labour = 1,500.00
- Deduction = 1,500.00 × 0.30 = **£450.00**
- Net = £1,050.00

Example — `<SUB_C>` at 0% gross, gross £12,000.00, materials £3,000.00:

- Labour = 9,000.00
- Deduction = **£0.00**
- Net = £12,000.00 (still file on CIS300)

## Don't conflate verification and employment status

Verifying a subcontractor and getting `netStandard` does **not** mean they're genuinely self-employed. HMRC can still challenge the employment status — if the working arrangement looks like employment (fixed hours, contractor's tools, no substitution right), HMRC may recategorise them as an employee and pursue PAYE/NIC liability on top of the CIS deduction. Consider HMRC's CEST tool separately before onboarding.
