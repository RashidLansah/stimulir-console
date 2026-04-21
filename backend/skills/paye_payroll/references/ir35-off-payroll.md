# Off-payroll working (IR35) — FPS indicator and deemed employment

IR35 is the rule that catches contractors who, were they not working through an intermediary (typically a personal service company / PSC), would be employees of the end client. Since April 2021 in the private sector, **responsibility for determining IR35 status rests with the end client** (if medium or large), who must then operate PAYE on payments to the contractor's PSC.

This reference covers the payroll side: how to process a deemed employment payment correctly and flag it on the FPS.

## Who is in scope?

### Small client exemption

If the end client is a **small private-sector company**, the old rules apply — the PSC itself self-assesses IR35 status and operates deemed employment internally. Small = at least 2 of 3:

- Annual turnover ≤ £10.2m
- Balance sheet total ≤ £5.1m
- Average employees ≤ 50

If the client is **medium or large, or in the public sector**, the new rules apply: the client (or an agency in the chain — the "fee-payer") operates PAYE. This is what this reference covers.

### The status determination statement (SDS)

The client issues an SDS to the contractor stating "inside IR35" or "outside IR35". This has to go to both the contractor and any agency / fee-payer in the chain. If "outside" → pay the PSC's invoices in full, no PAYE. If "inside" → operate PAYE on the deemed direct payment, subject to the adjustments below.

## Deemed employment payment — the calculation

When an off-payroll worker is "inside IR35":

1. Start with the invoice amount from the PSC (gross, exclusive of VAT).
2. Deduct **allowable materials / parts** (materials supplied in delivering the service — not travel or subsistence).
3. This is the **deemed direct payment** (DDP).

The DDP is treated as if paid directly to the worker as employment income:

- **PAYE** deducted at their normal tax bands.
- **Employee NIC** (Class 1) calculated at 8% / 2% above PT.
- **Employer NIC** (Class 1) calculated at 15% (2025/26) above ST £5,000.
- Apprenticeship Levy, if applicable.
- **Student loan** *not* deducted — off-payroll workers settle student loans via Self Assessment.

The PSC then invoices the client for:

- DDP (before PAYE/NIC — the client withholds those and pays to HMRC)
- VAT (if PSC is VAT-registered)

## The FPS flag

On the FPS that processes the deemed employment payment:

```json
"employment": {
  "offPayrollWorkerIndicator": true,
  "directorIndicator": false
}
```

Treat the worker as an ordinary FPS entry with:

- `<PAYROLL_ID>` — create a new one per worker, even if they've been engaged via an agency in the past
- `<NINO>` — from the SDS process (client must have this)
- Personal details (name, DOB, address, gender) — same as any employee
- Starter block on first FPS (typically declaration C — they have another job/source, namely their PSC)
- Tax code — usually `BR` (basic rate flat) unless HMRC issues a specific code on P6

## NI category

Off-payroll workers use **NI category A** by default. They are treated as employees for NIC purposes from the date their engagement starts, even if they're continuing a multi-year contract that was previously "outside IR35".

If the worker is over state pension age, use category **C** (employee NI exempt, employer still pays).

## No P45, no P60

Off-payroll workers:

- **Do not get a P45** when the engagement ends. The engagement ends when the contract ends or the contractor stops invoicing.
- **Do not get a P60**. They are not really employees for year-end purposes — their personal tax position is settled through their PSC's CT return and their Self Assessment.

Instead, give them a **statement** showing:
- Payments made to the PSC net of PAYE/NIC.
- PAYE deducted YTD.
- Employee NIC deducted YTD.
- NINO used.

This lets them reconcile to their PSC's accounts.

## Small-client scenario (old rules continue)

If the end client is small, the PSC operates IR35 itself:

- PSC director takes the contract into the PSC as revenue.
- PSC pays the director their normal salary, with PAYE and NIC.
- At year end, the director decides whether the contract was IR35-caught (via CEST or professional advice). If so, a **"deemed employment payment"** is made on 5 April, paying the PSC's undistributed profit from that contract out to the director as additional salary, with PAYE/NIC retrospectively.

This is a whole separate flow — the PSC's own payroll handles it. This skill runs the PSC's payroll the same way as any other employer; the IR35 determination drives what goes on the payroll.

## Statements of work (SOW) and outside-IR35 engagements

If the determination is "outside IR35":

- Client pays the PSC's invoice in full.
- No PAYE on the client side.
- No FPS flag required.

This isn't a payroll concern — it's just accounts payable paying a supplier invoice.

## Adjustments if the determination changes

If a worker is initially determined "outside" and mid-engagement re-assessed as "inside":

1. From the date of the new SDS, the fee-payer operates PAYE on all future payments.
2. Prior payments (under the "outside" determination) stay as they were — no retrospective PAYE.
3. New FPS records start from the first "inside" payment. Use a new `<PAYROLL_ID>` so the prior "outside" treatment isn't stitched into the worker's employment history.

Going the other way (inside → outside) is unusual and usually indicates the original determination was wrong. Errors of this kind are the worker's / PSC's problem to resolve via Self Assessment, not the fee-payer's.

## Agency chains

If there's an agency between the client and the PSC, the **fee-payer** (the party paying the PSC) operates PAYE. Usually that's the agency, not the end client. The client still issues the SDS.

Payroll agent perspective: ask the client "are you the fee-payer for this worker?". If yes, operate PAYE via this skill. If no (agency is fee-payer), the agency does it.

## Reporting

Off-payroll workers appear on regular FPS/EPS submissions. No separate RTI submission type. The `offPayrollWorkerIndicator` on FPS is what flags them to HMRC.

On EPS:

- **Employment Allowance does not apply** to the employer NIC on off-payroll payments. If the employer has both regular employees and off-payroll workers, only the regular-employee NIC counts toward the £10,500 EA pool. Payroll software must correctly attribute NIC sources.

## Common mistakes

- **Forgetting the `offPayrollWorkerIndicator`** on FPS. HMRC tracks this category for compliance — missing it can trigger enquiry.
- **Deducting student loan on off-payroll payments**. They settle via Self Assessment, not PAYE.
- **Issuing P45 when off-payroll engagement ends**. Give a statement, not a P45.
- **Claiming Employment Allowance against off-payroll worker employer NIC**. Not allowed.
- **Not issuing SDS**. The end client must — if missing, HMRC treats the fee-payer as both fee-payer and determiner, with penalty exposure.
- **Applying IR35 reform to a small private-sector client**. Small clients retain the old rules; responsibility is the PSC's.
