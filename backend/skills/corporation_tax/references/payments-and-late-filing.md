# Payments, payment references, late-filing and late-payment penalties

Filing the CT600 does not pay the tax. Payment is a separate step with its own deadline and its own consequences for getting it wrong. Late filing and late payment each carry distinct penalty regimes — a company can be penalised for one without the other.

Re-read the "File first, pay separately" and "Two deadlines are different" sections in SKILL.md. Every user-facing post-submission report must show filing reference, CT liability, payment deadline, and payment reference — not just filing confirmation.

## Payment deadline — non-QIP

Single lump sum: **9 months and 1 day after AP end**.

For an AP ending 31 March 2025, payment is due **1 January 2026**.

The "+1 day" is real and carved into legislation. Payments hitting HMRC on 31 December (9 months exactly) are technically early and fine. Payments hitting 2 January are late by 1 day and start accruing interest.

## Payment deadline — QIP and VLC QIP

See `quarterly-instalments.md`. Four dates during/around the AP, replacing the single 9m+1d deadline.

## Payment reference — structure and generation

The payment reference is 17 characters, generated per AP:

```
<UTR>A<AP_SEQ>A
```

Where:
- `<UTR>` = the 10-digit CT UTR (same across all APs for the company).
- `A` = literal letter A (fixed).
- `<AP_SEQ>` = 5-digit AP sequence number assigned by HMRC. Usually `00108` for the first AP being paid, incrementing by HMRC as new APs are opened.
- `A` = trailing literal A.

**Example**: for UTR `1234567890`, the first AP payment reference is `1234567890A00108A`. Second AP might be `1234567890A00208A`, etc. HMRC issues the specific reference for each AP on the company's Business Tax Account; do not guess — confirm from BTA.

The reference routes the payment to the **specific AP**. Using the wrong reference routes it to the wrong AP, which HMRC typically does not notice for weeks. Always confirm the AP-specific reference with the user before they pay.

## Payment channels

| Channel | Clearing time | Notes |
|---------|---------------|-------|
| **Faster Payments (online banking)** | Same day / same hour | Most common. Use CHAPS for very large amounts. |
| **CHAPS** | Same day | Guaranteed same-day settlement. Fee usually £20-£30. |
| **BACS** | 3 working days | Slower, free. |
| **Direct Debit** | Variable | Set up via BTA. Recommended for QIP to avoid missed dates. |
| **Debit / corporate credit card** | Same day (card processing) | 1.5%-ish surcharge on corporate credit; debit free. |
| **At a bank branch** | Same-day | With a personalised paying-in slip from HMRC. |
| **Post (cheque)** | 3 working days clearing | Mark as received on the day HMRC gets it, not when posted. Not recommended for tight deadlines. |

HMRC bank details for Faster Payments / CHAPS / BACS:

- Account name: `HMRC Cumbernauld` (or `HMRC Shipley` — check which office the user's CT record is at; it's on correspondence from HMRC).
- Sort code and account number: from `https://www.gov.uk/pay-corporation-tax/bank-details` (current at time of payment — do not cache).

## Late-payment interest

Interest runs on any late CT from the day after the due date until paid in full. Rate is **Bank of England base rate + 2.5%**, currently **7.5%** (check latest at `https://www.gov.uk/government/publications/rates-and-allowances-hmrc-interest-rates-for-late-and-early-payments`).

Interest is:
- **Not deductible** for CT purposes (so the true economic cost is ~7.5% / (1 − 0.25) ≈ 10% pre-tax equivalent for a 25%-rate company).
- Calculated daily on the outstanding balance.
- Automatic — HMRC bills it after the year end reconciliation, adds it to the BTA.

## Late-filing penalties — fixed and tax-geared

These bite on the **filing** deadline (12 months after AP end), not the payment deadline. Four tiers:

| Lateness | Penalty |
|----------|---------|
| 1 day late | **£100** fixed. |
| 3 months late | **£200** fixed (plus the £100 from day 1). |
| 6 months late | **10% of unpaid CT** at the 18m mark (tax-geared). HMRC estimates the tax if no return filed. |
| 12 months late | **Further 10% of unpaid CT** (another tax-geared penalty). |

**Repeat offender uplift**: if a company has been late filing in the previous two APs, the £100 and £200 fixed penalties become £500 and £1,000.

A company that files on time but hasn't yet paid owes only interest, not late-filing penalties. A company that pays on time but files late owes late-filing penalties on top. Report both streams separately.

## Late-payment penalties — separate regime

Distinct from late-filing. Under the Finance Act 2009 Schedule 56 regime:

- First missed payment date: no penalty for first default in a 12-month period (soft landing).
- Subsequent late payments: surcharges of 1%, 2%, 3% of outstanding CT applied at specific lateness thresholds.

In practice, for well-behaved companies the sole cost of late payment is interest. Penalties bite on repeat or egregiously late payers.

## Reasonable excuse and appeals

Penalties can be appealed if there was a "reasonable excuse" — typically genuine ill health, HMRC system outage, or documented third-party failure. Burden of proof is on the company. Common rejected excuses: "my accountant didn't tell me", "I was busy", "I didn't know the deadline". Accepted excuses: serious illness during the filing window, verified HMRC portal downtime covering the critical window.

Appeals use form SA371 (or via BTA), filed within 30 days of the penalty notice.

## Discovery assessments

HMRC can reopen a CT return beyond the normal amendment window (24 months from AP end) if:

- A **discovery** of undercharged tax has been made (new information, or a previously hidden position).
- The enquiry time limit has expired (normally 12 months from filing).

Time limits on discovery:

- **Normal (non-careless)**: 4 years from the end of the AP.
- **Careless**: 6 years.
- **Deliberate**: 20 years.

A well-prepared return with clean supporting documentation rarely triggers discovery. R&D claims, loss claims, and close-company loan structures are the areas HMRC most frequently disturbs with discovery assessments.

## Business Tax Account (BTA) — what the user sees

After a filed and paid CT return, the user's BTA (`https://www.tax.service.gov.uk/business-account`) shows under "Corporation Tax":

- List of APs with status: return filed / outstanding / under enquiry.
- CT liabilities per AP with breakdown (core CT, s455, R&D credit, total).
- Payments received, allocated to each AP.
- Interest and penalties charged, if any.
- Payment reference for each open AP.

Point the user to the BTA after submission to see the live record. Discrepancies between what the CT600 submitted and what BTA shows should be escalated — HMRC sometimes recalculates silently and the BTA is the source of truth for what HMRC believes the company owes.

## Overpayments and repayments

If CT paid > CT due (e.g. from QIP overpayment, R&D payable credit, s458 relief), HMRC repays:

- To the bank details on the CT600 (boxes 920-935), or
- To the company's BTA as a credit against future liabilities (if no bank details provided).

Repayments usually clear within 4-6 weeks for routine overpayments; 6-12 weeks for R&D payable credits (sometimes faster on clean claims); longer if the claim is under enquiry.

Interest on repayments (HMRC paying the company): **Bank of England base rate − 1%**, minimum 0.5% — currently 4.0% (check latest). Tax-free for the company (not taxable income).

## Post-submission checklist for the user

After a successful submission:

1. Record the HMRC correlation ID and IR mark as the filing reference.
2. Record the CT liability per CT600 box 235 net of reliefs.
3. Note the payment deadline: 9m+1d after AP end for non-QIP, or QIP schedule dates.
4. Note the AP-specific payment reference (confirmed from BTA).
5. Note the filing deadline: 12 months after AP end (already met if we just submitted).
6. If R&D payable credit claimed: note expected repayment window (4-6 weeks).
7. If s458 relief claimed: note the 9m+1d delay before refund.
8. Set a reminder for the next AP's filing and payment.

## Common mistakes

- **Filing on time, forgetting to pay**. The filing confirmation gives no payment prompt. Always include the payment info in the user-facing post-submission report.
- **Paying to the wrong AP reference**. Uses last year's reference for this year's payment. HMRC sits on the cash in suspense; the user gets a late-payment notice for the AP that was actually due.
- **Paying total cost without splitting s455 from core CT**. Single payment with the correct AP reference is fine — HMRC allocates internally. But don't let the user pay only the core CT thinking s455 is separate; it isn't — they are one payment.
- **Missing the 30-day penalty appeal window**. Appeals filed late are rejected without consideration.
- **Forgetting QIP is a different deadline structure**. Non-QIP assumption for a QIP company means the first instalment is already 3+ months late by the time the CT600 is filed.
- **Assuming "filed" = "paid"**. They are two different workflows with two different deadlines and two different penalty regimes.
