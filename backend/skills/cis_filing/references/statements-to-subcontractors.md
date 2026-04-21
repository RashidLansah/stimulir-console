# Payment and deduction statements (CIS302)

Every subcontractor who was paid in a tax month must receive a written **payment and deduction statement** (often called "CIS302" or just "CIS statement") from the contractor within **14 days of the end of the tax month**. These statements are how subcontractors evidence their suffered CIS for their own tax returns (SA for sole traders, EPS for Ltd companies — see `subcontractor-suffered-offset.md`).

Re-read the "Always file something" and "Always verify on HMRC side" sections in `SKILL.md` — statements follow the CIS300 submission, they don't precede it.

## Who gets a statement

- **Every subcontractor paid in the tax month**, regardless of rate.
- Gross-status subcontractors get a statement too (even though deduction is zero) — they need the paper trail for their own records and HMRC enquiry protection.
- Multiple payments to the same subcontractor in one tax month = **one statement** per tax month, showing aggregated totals. Not one per payment.

## Timing

- Tax month ends 5th of the month.
- Statements must reach the subcontractor within **14 days** — i.e. by the **19th** of the same month the CIS300 is due.
- Practical workflow: generate statements immediately after CIS300 submission, send the same day.

## Required fields

HMRC's published specification for the statement lists mandatory fields. Omit any of these and the statement is non-compliant:

| Field | Source |
|---|---|
| Contractor's name | `<CONTRACTOR_NAME>` |
| Contractor's address | Business address on the CIS registration |
| Contractor's UTR | `<CONTRACTOR_UTR>` — 10 digits |
| Contractor's accounts office reference | 13-char ref (same as PAYE/CIS payment ref) |
| Contractor's scheme reference | `<SCHEME_REF>` |
| Tax month end date | e.g. `5 April YYYY` |
| Subcontractor's name | Exact name used for verification |
| Subcontractor's UTR | `<SUB_UTR>` |
| Subcontractor's verification reference | `V` + 10 digits — required if deducted at 20% or 30%; omit if gross |
| Gross amount paid (ex-VAT) | `£X` |
| Cost of materials | `£X` (matches CIS300 entry) |
| Amount of CIS deduction | `£X` (matches CIS300 entry) |

The net paid can be shown for clarity but isn't strictly required.

## Format

- **Paper or electronic**, contractor's choice. Email PDF is common and compliant.
- Must be in a form the subcontractor can keep for their records (not disappearing chat).
- No prescribed HMRC template — any layout meeting the field requirements is fine. Many contractors use their accounting software's CIS statement template (Xero, QuickBooks, Sage, FreeAgent all auto-generate).

## Sample layout

```
PAYMENT AND DEDUCTION STATEMENT

From:                    <CONTRACTOR_NAME>
Address:                 <CONTRACTOR_ADDRESS>
Contractor UTR:          <CONTRACTOR_UTR>
Accounts office ref:     <ACCOUNTS_OFFICE_REF>
Scheme reference:        <SCHEME_REF>

To:                      <SUB_NAME>
Subcontractor UTR:       <SUB_UTR>
Verification reference:  V1234567890   (omit if gross)

For tax month ending:    5 April YYYY

Gross amount paid:       £4,800.00
Less cost of materials:  £  800.00
Labour element:          £4,000.00
CIS deduction (20%):     £  800.00
Net paid:                £4,000.00

This statement is issued under the Construction Industry Scheme.
Please retain it for your records and your tax return.
```

## Worked example — matches the CIS300 example

Three subcontractors from `cis-monthly-return.md`. Three statements go out:

- `<SUB_A>` Brickwork Ltd: gross £4,800.00, materials £800.00, deduction £800.00, net £4,000.00, ref `V1234567890`.
- `<SUB_B>` Smith Plastering: gross £1,500.00, materials £0.00, deduction £450.00, net £1,050.00, ref `V2345678901`.
- `<SUB_C>` Jones Groundworks Ltd: gross £12,000.00, materials £3,000.00, deduction **£0.00**, net £12,000.00, ref — gross status, omitted.

All three sent within 14 days of tax month end. `<SUB_A>` and `<SUB_B>` use the statements to reclaim via their SA / EPS. `<SUB_C>` files for its records.

## Late or missing statements

HMRC penalty for failing to issue statements: up to **£3,000 per subcontractor per tax month**. Rarely enforced for first offences but real when it escalates.

If you discover a missing statement after the 14-day window:

- Issue it immediately, dated the tax month end.
- Don't backdate the "issued on" timestamp — just issue it now.
- Note the lapse internally and check for others in the same month.

## Handling corrections

If the CIS300 is amended after statements were issued (e.g. materials split was wrong), **re-issue the affected statements** with the corrected figures. Label them "Replaces statement dated `<original>`" to avoid confusion at the subcontractor's end. Keep both versions in the contractor's records.

## Digital delivery

If emailing PDFs:

- Send from a traceable address (not a personal webmail) so the subcontractor can verify authenticity.
- Subject line like `"CIS Statement — <CONTRACTOR_NAME> — Tax month ending 5 <MONTH> <YEAR>"`.
- One PDF per subcontractor, not one PDF with everyone's statements concatenated (confidentiality).
- Keep the outbox record for 3 years.

## Annual reconciliation for the subcontractor

At tax year end, subcontractors cross-check their statements against their own records. If a contractor forgot to issue statements, the subcontractor can report them to HMRC. Make that unlikely by running a **statement audit** every 3 months: reconcile the CIS300 lines submitted vs the statements actually sent.
