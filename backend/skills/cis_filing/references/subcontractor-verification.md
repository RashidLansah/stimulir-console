# Subcontractor verification (CIS301)

Verification tells the contractor **which deduction rate to apply** when paying a subcontractor. You must verify every subcontractor before their first payment, and re-verify if they become inactive or if their status has changed. Re-read the "Deduction rate fallback defaults to 30%" section in `SKILL.md` before relying on any returned rate.

## When to verify

| Situation | Action |
|---|---|
| New subcontractor, never paid before | Verify before first payment |
| Subcontractor paid within the last 2 years and not marked inactive | Reuse stored verification ref + rate |
| No payment for 6 months | Mark inactive, re-verify before next payment |
| No payment for 2 years | HMRC auto-marks inactive, always re-verify |
| Subcontractor reports status change (e.g. got GPS, lost GPS, changed entity type) | Re-verify immediately |
| Sole trader → Ltd or similar restructure | New entity → verify the new UTR as if new |

## API call — CIS301 verification

Endpoint covered in `api-walkthrough.md`. Logical inputs and outputs:

**Inputs:**

- `<CONTRACTOR_UTR>` — the contractor's own UTR (the caller).
- `<SCHEME_REF>` — the contractor's CIS scheme reference.
- `<SUB_UTR>` — the subcontractor's UTR (10 digits).
- `<SUB_NAME>` — the subcontractor's registered name exactly as HMRC holds it (trading name is not enough).
- For a Ltd subcontractor: `<SUB_COMPANY_NUMBER>` (Companies House 8-char).
- For a partnership: partnership UTR + one partner's name/UTR.

**Outputs:**

- `verificationRef` — format `V` + 10 digits (e.g. `V1234567890`). Persist this; it goes on the CIS300 and CIS302.
- `matched` — boolean. `true` if HMRC found the subcontractor.
- `taxTreatment` — one of:
  - `gross` — 0% deduction, subcontractor holds gross payment status.
  - `netStandard` — 20% deduction, registered for CIS.
  - `netHigher` — 30% deduction. Either HMRC could not match the subcontractor (`matched: false`) or the subcontractor is unregistered.

## Three verification outcomes

### 1. Gross (0%)

Returned when the subcontractor holds GPS and passes HMRC's annual Tax Treatment Qualification Test. Pay the full invoiced labour without deduction. **Still file them on the CIS300** — gross-status subcontractors go on the return with `deduction: 0.00`, not omitted.

### 2. Net standard (20%)

Returned when the subcontractor is registered for CIS but does not hold GPS. Deduct 20% from the labour element on every payment.

### 3. Net higher (30%) — the fallback

Returned when HMRC cannot match the UTR + name combination, or when the subcontractor is not registered for CIS. **Do not second-guess this.** If HMRC says 30%, deduct 30%.

If the subcontractor later registers, re-verify — HMRC will start returning `netStandard` once their record updates. The over-deducted amounts aren't refundable mid-year through the contractor; the subcontractor recovers them via SA or CT.

## Common match failures

When `matched: false` and the outcome is `netHigher`, check:

- **Name spelling** — e.g. `"Bob Smith Building"` vs `"Robert Smith Building"`. HMRC is strict.
- **Trading name vs registered name** — sole trader registered as `"Robert Smith"` even if trades as `"Bob's Bricks"`. Use the registered name.
- **Ltd company suffix** — `"Smith Construction"` vs `"Smith Construction Ltd"`. Include `Ltd`/`Limited` exactly as on Companies House.
- **UTR typo** — 10 digits, no spaces. A single wrong digit produces 30%.
- **Partnership verified as sole trader** — different endpoint inputs. See the partnership section below.

Ask the subcontractor to confirm **the name exactly as HMRC holds it** (they can see it on their own SA / CT account) and retry.

## Verifying partnerships

A partnership has a **partnership UTR**, separate from each partner's personal UTR. The verification payload needs:

- Partnership UTR
- One partner's full name + personal UTR (HMRC uses this to cross-check the partnership record)

If you only have the partner's personal UTR and treat the partnership as a sole trader, the match will fail and default to 30%.

## Verifying limited companies

Ltd subcontractors need:

- Company UTR (10 digits — this is the company's own CT UTR, not the director's personal UTR).
- Company name exactly as on Companies House.
- Company registration number (8-char CRN, e.g. `12345678`).

A Ltd subcontractor that also suffers CIS will reclaim it via EPS — see `subcontractor-suffered-offset.md`.

## Storing the verification result

Persist per subcontractor:

| Field | Example |
|---|---|
| `<SUB_UTR>` | `1234567890` |
| `<SUB_NAME>` | `Brickwork Ltd` |
| `<SUB_ENTITY_TYPE>` | `company` / `partnership` / `sole_trader` |
| `verificationRef` | `V1234567890` |
| `taxTreatment` | `netStandard` |
| `verifiedAt` | `YYYY-MM-DD` |
| `lastPaidMonth` | `YYYY-MM` |
| `inactive` | `false` |

Before each month's CIS300, scan the list: any `lastPaidMonth` older than 6 months → re-verify. Any entity change → re-verify.

## Re-verification

Same endpoint, same inputs. HMRC returns a **new** verification reference each time — do not reuse the previous one on a subsequent CIS300. Old references remain valid for returns already filed.

## If verification fails technically

If the API returns a 5xx or times out, retry with exponential backoff (see `api-walkthrough.md`). **Do not pay the subcontractor without a verification result** — paying at 20% on an assumption exposes the contractor to under-deduction penalties if HMRC actually says 30%.
