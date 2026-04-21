# Change of VAT details (VAT484, VAT group, scheme changes)

VAT484 is the catch-all form for non-financial changes to a VAT registration — address, bank details, business type, return dates, partnership composition. Not on the MTD API; handled via online form.

## VAT484 — change of registered details

### Service URL

`https://www.tax.service.gov.uk/shortforms/form/VAT484`

Or accessible from the VAT Online account under "Change your business details".

### What VAT484 covers

- Trading address (not the registered office — for Ltd companies that's a Companies House AD01, separate skill).
- Principal place of business if different from trading address.
- Business name or trading name (not legal name for Ltd — legal name change is Companies House NM01 + notify HMRC).
- Business type (sole trader, partnership, Ltd company, etc. — though a change of legal entity usually requires VAT7 deregistration + VAT1 re-registration or VAT68 transfer).
- Bank account for VAT refunds.
- VAT return dates (change from e.g. March/June/Sept/Dec quarters to Feb/May/Aug/Nov).
- Contact details (phone, email).
- Partnership composition (alongside VAT2 — see below).

### What VAT484 does NOT cover

- Legal entity change (sole trader → Ltd) — needs VAT7 deregistration + VAT1 or VAT68.
- Scheme changes (flat-rate join/leave, etc.) — separate forms per scheme, see below.
- Adding a new branch / division — VAT53 for divisional registration.

### Steps (browser)

1. **Open the service URL in a fresh tab** (`tabs_create_mcp`). Reject analytics cookies.
2. **Sign in** via Government Gateway.
3. **Select the VRN** if multiple.
4. **Pick the field(s) to change** — the form presents checkboxes for each type of change; tick as appropriate.
5. **Enter the new values.** For address changes, follow the same field-split rules as Companies House (don't repeat the building number in Address line 1 — see `companies-house-filing/references/address-changes.md` for the duplicate-display explanation; it applies anywhere UK addresses are entered).
6. **Effective date of change** — usually today. Bank details take effect on the next refund.
7. **Review and submit.** Pause with `AskUserQuestion` summarising old → new values.
8. **Capture the reference number** from the confirmation.
9. Tell the user: changes take 15 working days, HMRC will write to confirm, and they should check `GET /organisations/vat/{vrn}` after 15 working days to verify the new details are reflected.

## Changing VAT return dates

Call `GET /organisations/vat/{vrn}` to see current stagger group. There are three quarterly stagger groups:

- **Stagger 1:** quarters ending March, June, September, December.
- **Stagger 2:** quarters ending April, July, October, January.
- **Stagger 3:** quarters ending May, August, November, February.

Change via VAT484 — pick the new stagger. HMRC will apply the change from the next possible period boundary. There may be a shortened stub period to transition.

Monthly returns (instead of quarterly) — request via VAT484. HMRC grants it if the business is typically in a repayment position (more input VAT than output VAT) and wants faster refunds. Not for businesses in a payment position.

## Changing bank details

Used for VAT refunds. The refund goes to the bank account on file — if the user switches banks and forgets, refunds go to the closed account and bounce back, delaying receipt.

Update via VAT484. Change takes effect on the next refund, usually within 15 working days. Until then HMRC uses the old details.

## VAT group changes

VAT groups let two or more associated companies register as one VAT entity, share a VRN, and disregard intra-group supplies.

### Forming a VAT group

- Each company must be a body corporate (Ltd, Plc, some LLPs).
- All companies must be under common control (one controls the others, or all controlled by the same person/entity).
- Form **VAT50/51** submitted jointly.
- Takes 60-90 days for HMRC to process.

### Adding a company to an existing group

- Form **VAT50** (application to add).
- Existing group VAT number carries forward.

### Removing a company

- Form **VAT51** (notification of change in group).

### Dissolving a group

- Form **VAT56** (notification of dissolution).

None of these are on the MTD API. All paper-style online forms through the VAT Online account.

## Partnership composition changes (VAT2)

When partners join or leave an ongoing partnership (the partnership itself continues):

- Update via **VAT2** — see `registration.md`.
- File VAT484 alongside if the partnership's name or trading address also changes.
- The VRN is unaffected — partnerships are distinct legal entities from their partners.

If all partners leave and the business continues under a sole trader or different entity, that's a legal-entity change (VAT7 + VAT1, or VAT68).

## Scheme changes

### Joining flat-rate

Form **VAT600 FRS** — online at `www.gov.uk/government/publications/vat-application-to-join-the-flat-rate-scheme-vat600frs`. HMRC usually backdates to the start of the next VAT period after application. See `schemes.md` for eligibility.

### Leaving flat-rate

Write to HMRC or use the "contact us" function in the VAT Online account. Must leave if VAT-inclusive turnover exceeds £230k. Can leave voluntarily at any time — leaving is effective from the date HMRC acknowledges.

### Joining cash accounting

No form. Start using it from the next VAT period, provided eligible (turnover < £1.35m). No application required — eligibility is self-assessed.

### Leaving cash accounting

No form. Stop using it from the next VAT period. Must leave if turnover exceeds £1.6m (measured over the previous 12 months). Adjustment needed on the final cash-basis return to account for outstanding debtors and creditors.

### Joining annual accounting

Form **VAT600 AA**. Join date is usually the start of the next accounting year. Takes effect once HMRC confirms.

### Leaving annual accounting

Write to HMRC. Must leave if turnover exceeds £1.6m. Return to standard quarterly from the effective date.

## After any change — verify

Most changes take effect after HMRC processing (15 working days for VAT484, 60-90 days for group changes, 30 days for scheme changes).

Re-check via:

```http
GET {baseUrl}/organisations/vat/{vrn}
Accept: application/vnd.hmrc.1.0+json
```

The response includes current name, address, scheme, stagger, and status. If the change hasn't propagated after the expected window, the user can chase HMRC via the VAT Online account's "send a message" function — quote the VAT484 (or other form) reference number.
