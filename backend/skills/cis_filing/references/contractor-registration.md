# Contractor registration (CIS305) and subcontractor registration

Anyone who pays subcontractors for construction work is a **contractor** for CIS purposes and must register before the first payment. This reference covers contractor registration (CIS305), de-registration (CIS341), and the adjacent subcontractor-registration flow. Re-read the "When not to use this skill" section in `SKILL.md` before touching Self Assessment / CT registrations.

## Who needs to register as a contractor

- Any business paying subcontractors for construction operations in the UK.
- "Deemed contractors" — non-construction businesses whose construction spend exceeds **£3 million in any rolling 12-month period** (e.g. a retailer doing a big fit-out programme).
- A limited company paying its own directors for construction work via a personal service company — still register.

If the user is unsure whether their work counts as **construction operations**, point them at HMRC's CIS Regulations list (broadly: building, demolition, installation, painting & decorating, site clearance — with carve-outs for architecture, surveying, carpet fitting).

## Registration routes

CIS registration is **not** fully exposed on the CIS API as of the current HMRC roadmap. The registration itself still goes through either:

- **PAYE Online / Business Tax Account** — for contractors who already have a PAYE scheme (most common; CIS is added as a capability to the existing scheme).
- **New PAYE + CIS scheme** — contractors without existing PAYE register for both at once via the online PAYE registration form.
- **Phone** — HMRC CIS Helpline (0300 200 3210) for edge cases.

This skill's role during registration: collect the right data, confirm the entity type, and hand off to `hmrc-gateway-auth` for the BTA sign-in. **Pause for credentials as always.**

## Data required for CIS305

Collect before starting:

| Field | Sole trader | Partnership | Limited company |
|---|---|---|---|
| Business name | Yes | Yes | Yes (exact Ltd name) |
| Trading address | Yes | Yes | Yes |
| UTR | Personal SA UTR | Partnership UTR | Company CT UTR |
| National Insurance number | Yes | Each partner | Not applicable |
| Companies House number | — | — | CRN (8 chars) |
| Date first payment to subcontractors | Yes | Yes | Yes |
| Existing PAYE reference, if any | If applicable | If applicable | If applicable |
| Estimated annual construction spend | Yes | Yes | Yes |

If the contractor has an existing PAYE scheme, register CIS as an **addition** to that scheme — the accounts-office reference stays the same, CIS deductions are paid in the same monthly lump as PAYE, and the scheme reference is the familiar `<SCHEME_REF>` already in use.

## Walkthrough — adding CIS to an existing PAYE scheme

1. Authenticate into BTA via `hmrc-gateway-auth`.
2. Navigate to **PAYE for Employers → Add CIS** (exact path depends on BTA version).
3. Confirm the existing `<SCHEME_REF>` on screen matches what the user expects.
4. Declare date of first subcontractor payment and estimated annual spend.
5. Acknowledge the statutory obligation (monthly returns, verification, statements, penalties).
6. Submit.
7. HMRC confirms CIS is active on the scheme — capture the confirmation reference.
8. Contractor can now call the CIS API verification endpoint; first successful verification confirms the scheme is live in the CIS system.

Turnaround is usually immediate for addition to existing PAYE. For brand-new schemes, allow up to 2 weeks.

## Walkthrough — brand-new contractor (no existing PAYE)

1. Register for PAYE via the online PAYE registration form — this creates `<SCHEME_REF>` + accounts-office ref.
2. On the same form, tick the option for **CIS**. HMRC creates both capabilities on one scheme.
3. Wait for the activation letter (contains the scheme ref, accounts-office ref, and PAYE Online activation code).
4. Activate PAYE Online; CIS becomes available under the same login.
5. Proceed as above.

## De-registration (CIS341)

When the contractor stops engaging subcontractors (permanently):

1. File any outstanding CIS300s including the final month.
2. Pay any outstanding CIS deductions.
3. Write to HMRC or phone the CIS Helpline to request de-registration — there is no fully online CIS341 at time of writing.
4. State the **last date subcontractors were paid**.
5. HMRC closes the CIS capability on the scheme. If PAYE continues (e.g. employees remain), PAYE stays open.

**Don't de-register over a slow patch.** If the contractor might pay subcontractors again within six months, file **nil returns** instead (see `nil-returns.md`). Use the `inactivity` flag on a nil return to tell HMRC you expect no payments for the next six months — this suspends the monthly return requirement without closing the scheme.

## Subcontractor registration (adjacent, not owned here)

Subcontractors must also register with HMRC for CIS to get the 20% rate instead of 30%:

- **Sole traders** — register for Self Assessment; CIS capability is added on the same UTR. This is owned by `self-assessment`.
- **Partnerships** — register the partnership for SA; each partner also on personal SA.
- **Limited companies** — registered for CIS via their CT account (companies automatically have CIS capability once they've declared construction operations on the CT registration form).

This skill's contribution: if a subcontractor verification comes back as `netHigher` (unmatched), the contractor can advise the subcontractor to complete their CIS registration through the appropriate route — and re-verify in 2-3 weeks once HMRC's register updates.

## Gross payment status — separate application

Don't confuse **being registered** (moves the sub from 30% to 20%) with **holding GPS** (moves the sub from 20% to 0%). GPS is a separate application and meets the three tests in `deduction-rates.md`.

## Post-registration checklist

- Scheme reference captured (`<SCHEME_REF>`)
- Accounts-office reference captured (13 chars, for paying HMRC)
- CIS capability confirmed live (first verification call succeeds)
- First tax month identified (based on date of first subcontractor payment)
- Calendar reminders set: tax month end (5th) + CIS300 due (19th) + payment due (22nd)
- EPS setup checked if the contractor is also a Ltd subcontractor (cross-link to `paye-payroll`)
