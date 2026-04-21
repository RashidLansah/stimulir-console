# Offsetting CIS suffered (limited-company subcontractors)

Limited-company subcontractors who have CIS **deducted from them** (suffered) by main contractors can offset those deductions against the PAYE/CIS/NIC they owe HMRC for the same monthly period. This is claimed through the **Employer Payment Summary (EPS)** as part of PAYE RTI. This skill owns the CIS-side calculation and hand-off; `paye-payroll` owns the actual EPS submission.

## Who this applies to

- **Limited-company subcontractors** (including single-director PSCs). They have a PAYE scheme because they employ at least themselves.
- **Not sole-trader subcontractors** — they have no PAYE scheme to offset against, so their CIS suffered is credited through Self Assessment at year-end. See `self-assessment`.
- **Not partnerships** — individual partners claim through their own SA.

## The monthly mechanics

For each tax month (6th → 5th):

1. **Collect CIS302 statements** from every main contractor who paid the company. The statement shows: gross, materials, labour, deduction. The **deduction** figure is what the company has "suffered".
2. **Sum the deductions** across all main contractors for that tax month.
3. **Record on the EPS** for the same tax month in field `<EPS_CIS_SUFFERED>`.
4. `paye-payroll` submits the EPS before the 19th (alongside or after the FPS for the same month).
5. HMRC reduces the month's PAYE/NIC/CIS-due liability by the suffered amount.

Pseudo-formula:

```
monthly_payment_to_hmrc =
    PAYE_income_tax_due
  + NIC_employer_due
  + NIC_employee_due
  + CIS_deductions_owed_as_contractor
  − CIS_suffered_claimed_via_EPS
  − employment_allowance_used (if any)
```

If the result is negative (suffered > due), **the credit rolls forward** to the next tax month. It does not refund mid-year via this mechanism.

## Year-end refund

At the end of the tax year (5 April), if there's a net credit (cumulative CIS suffered exceeds cumulative PAYE/NIC/CIS-due liability), the company can reclaim the balance:

- **Mid-year** — no refund through EPS; credit stays with HMRC.
- **Post 5 April, after the final FPS+EPS for the year** — write to HMRC's CIS Repayment team (or use the BTA CIS section if the contractor is signed up for online refunds). Provide the scheme ref, the year, and the suffered / liability totals per month.
- If the company owes **Corporation Tax**, HMRC may offset the refund against CT due rather than pay it out. Mention this to the user — they can request repayment rather than offset if preferred, but HMRC defaults to offset when possible.

## Data to collect per main contractor paying the company

For each month's EPS, for each main contractor who deducted from the company:

| Field | Example |
|---|---|
| Main contractor name | `<CONTRACTOR_NAME>` |
| Main contractor UTR | `<CONTRACTOR_UTR>` |
| Main contractor scheme ref | `<SCHEME_REF>` |
| Statement number / date | `<STATEMENT_REF>` |
| Tax month | `YYYY-MM` |
| Gross invoiced (ex-VAT) | `£X` |
| Materials | `£X` |
| Labour | `£X` |
| Deduction (suffered) | `£X` |

Retain these for 3 years (HMRC enquiry window for CIS).

## Common mistakes

- **Claiming suffered on the FPS, not the EPS.** The FPS carries the employer's payroll data. EPS is the only place to declare CIS suffered.
- **Claiming the wrong month.** The tax month for EPS purposes is the **month the CIS statement belongs to**, not the month it arrived in the post. If the statement is dated `tax month ending 5 Mar`, claim it on the EPS for `YYYY-03`.
- **Claiming without a statement.** HMRC can ask for the CIS302 evidence at enquiry. Don't claim deductions you don't have paperwork for.
- **Sole traders trying to use EPS.** See `self-assessment` — sole traders credit at year-end only.
- **Double-claiming as contractor and subcontractor.** A company that is **both** pays CIS (as contractor) on line A and reclaims CIS (as subcontractor) on line B of the same EPS — these are net off in HMRC's settlement, but they're two distinct fields. Don't fold them into one.

## Hand-off to `paye-payroll`

Once you've built the monthly suffered total, invoke `paye-payroll` with:

```
scheme_ref:       <SCHEME_REF>
tax_month:        YYYY-MM
cis_suffered:     £X.XX
cis_deducted:     £X.XX    # if the company is also a contractor
payment_due_date: 22nd of the following month (electronic)
```

`paye-payroll` builds the EPS payload, submits it, and confirms the acknowledgement. This skill's job ends at the hand-off; don't try to submit EPS directly from here.

## Year-end refund claim (post 5 April)

Once the tax year is closed and the final FPS/EPS is in:

1. Reconcile: sum of monthly suffered (per EPS) vs sum of monthly liability.
2. If net credit, gather evidence: all CIS302 statements for the year, scheme ref, company UTR.
3. Submit refund request via BTA CIS Repayment section (or post to HMRC's CIS Repayment team — address in current HMRC correspondence).
4. HMRC response: refund to bank account, or offset against CT / PAYE / VAT. 4-8 week turnaround typically.
5. Record the repayment reference in the company's records.

Confirm with the user whether they want **direct refund** or **offset against CT**. Both are valid; neither is the universal default.
