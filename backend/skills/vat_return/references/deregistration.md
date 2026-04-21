# VAT deregistration (VAT7, VAT68)

Deregistration is ending the user's VAT registration. Most often triggered when taxable turnover drops below the deregistration threshold, or the business ceases trading. Like registration, it's handled on an online form — not via the MTD API.

## Deregistration threshold

**£88,000** — anticipated taxable turnover in the **next 12 months**. Slightly below the £90k registration threshold to prevent churn.

Voluntary deregistration is allowed at any time below threshold. Compulsory deregistration is triggered by:

- Cessation of business (sold, dissolved, no longer trading).
- Sale of the business as a going concern — though VAT68 to transfer the registration may be preferable.
- Change of legal entity (sole trader → Ltd company — the new Ltd must register separately, sole trader deregisters).
- Joining a VAT group (the individual registration ends; the group registration takes over).

## VAT7 — cancel VAT registration

### Service URL

`https://www.tax.service.gov.uk/shortforms/form/VATDeReg`

### What the user needs

- Government Gateway sign-in.
- VRN.
- Reason for deregistration.
- Date from which they want to deregister (usually the date the threshold test was met, or the cessation date).
- Estimated turnover for the next 12 months (to justify below-threshold deregistration).
- Details of any stock, assets, or equipment held at deregistration — see stock adjustment below.

### Effective date of deregistration

HMRC usually accepts the date the user requests, provided the threshold test supports it. After the effective date:

- Stop charging VAT on sales.
- Can't reclaim input VAT on purchases.
- Must keep VAT records for 6 more years.
- Can't display the VRN on invoices or website.

### Steps (browser, API-unavailable)

1. **Open the service URL in a fresh tab** (`tabs_create_mcp`). Reject analytics cookies.
2. **Sign in** via Government Gateway — pause for user credentials.
3. **Select the VRN** if the user has multiple registrations.
4. **Select deregistration reason** — from the dropdown (ceased trading, below threshold, joining VAT group, legal entity change, transfer of going concern, other).
5. **Enter the effective date.**
6. **Estimated next-12-months turnover** — below £88k to justify voluntary deregistration.
7. **Declare stock and assets held.** See below.
8. **Review and submit.** Pause with `AskUserQuestion` to confirm — especially the effective date and the below-threshold declaration.
9. **Capture the reference number.**
10. Tell the user: expect confirmation by letter within 3 weeks, they must continue to charge VAT until HMRC confirms the deregistration, and they must file a **final return** covering the period up to the deregistration date.

## The final return (stock adjustment)

The final VAT return is **not** a normal quarterly return — it covers the period from the start of the current quarter to the deregistration date, and includes an important adjustment:

**If the user holds stock and assets on which input VAT was reclaimed, and the total VAT on those items is over £1,000, output VAT must be declared on the final return as if selling those items to themselves.**

### What to include in the stock-asset adjustment

- Stock-in-hand on which VAT was reclaimed.
- Capital assets (equipment, vehicles) on which VAT was reclaimed, valued at market value at deregistration.
- Assets held under the Capital Goods Scheme (separate rules — land, buildings over £250k; computer equipment over £50k).

### What to exclude

- Items on which input VAT was **not** reclaimed (e.g. pre-registration purchases not eligible, exempt-use assets).
- Items worth less than £1,000 total VAT — no adjustment needed under the £1,000 de minimis.
- Goodwill and intangibles.

### Worked example

User deregisters holding:

- Laptop bought 18 months ago for £1,200 + £240 VAT (reclaimed). Market value now £600 → output VAT = £600 × 20% = £120.
- Stock cost £3,000 + £600 VAT (reclaimed), still held → output VAT = £3,000 × 20% = £600 (on cost, per HMRC's approach).
- Total stock-asset VAT adjustment = £720 → add to Box 1 of the final return.

If the total is under £1,000, no adjustment. The £1,000 test is on the VAT amount, not the asset value.

### Filing the final return

Still goes via the MTD API. The effective date of deregistration ends the MTD period, but the obligation appears in the API as usual. Call `GET /obligations` — HMRC creates a final obligation covering the stub period from the start of the current quarter to the deregistration date.

Submit as normal via `POST /returns` with the stock-asset adjustment included in Box 1.

## VAT68 — transfer of going concern (keep the VAT number)

Used when one business sells another as a going concern and both parties want to keep the existing VRN rather than the seller deregistering and the buyer getting a new one.

### When to use

- Sole trader incorporating as a Ltd company — same business, different legal entity, keep the VRN.
- Sale of business to another VAT-registered entity where they agree to take over the VRN.
- Partnership restructuring.

### Pros

- Buyer doesn't need to register separately.
- Historic VAT records, history, and penalty record transfer with the number.
- No stock-asset adjustment required on the final return for the seller.

### Cons

- Buyer inherits **all** VAT liabilities of the seller, including undiscovered errors. Due diligence matters.
- Both parties must agree in writing — form signed by both.

### Process

Form VAT68 is paper-style online, at `www.gov.uk/government/publications/vat-request-for-transfer-of-a-registration-number-vat68`. Both parties sign. Submit through the VAT Online account or post. HMRC processes within 6 weeks.

Until HMRC confirms, the seller continues to charge VAT using the VRN; once confirmed, the buyer takes over.

## VAT2 — partnership composition changes on deregistration

If a partnership partially changes (one partner leaves, the rest continue), it's usually a **VAT2 update**, not a deregistration. Full deregistration only applies if the partnership dissolves or transfers as a going concern.

If all partners leave and one continues as a sole trader → that's a deregistration of the partnership + new registration of the sole trader, or a VAT68 to transfer the number.

## Post-deregistration checklist

- Final return filed with any stock-asset adjustment.
- VAT charged on all invoices up to the effective date; no VAT on invoices after.
- VRN removed from website, invoice templates, email footers.
- Customers notified if they need to update their systems.
- VAT records retained for 6 years from deregistration date.
- `GET /organisations/vat/{vrn}` eventually returns a deregistered status (allow 15 working days after HMRC confirmation).

## Re-registering after deregistering

The user can re-register if circumstances change (turnover grows again). Standard VAT1 process. If re-registering within 2 years of deregistration and the business hasn't meaningfully changed, HMRC may reactivate the same VRN — worth asking during the VAT1 process. Otherwise a new VRN is issued.
