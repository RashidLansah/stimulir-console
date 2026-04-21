# VAT registration (VAT1, VAT1A, VAT2, threshold monitoring)

Registration is one of the few VAT operations that isn't on the MTD API. It's done through the online VAT registration service — effectively a guided VAT1 form — with fallbacks to paper VAT1A and VAT2 for edge cases. Re-read the "£90k rolling threshold" section in `SKILL.md` before you advise the user whether they need to register at all.

## The threshold test

Compulsory registration triggers when **any** of:

- **Rolling 12-month** taxable turnover exceeds £90,000 (from 1 April 2024). Check every month — not the tax year.
- **Next 30 days alone** are reasonably expected to exceed £90,000 (signed contract, large confirmed order).
- Taking over a going concern that was already VAT-registered (use VAT68 instead of VAT1 to keep the number — see `deregistration.md`).

Once triggered, the user has **30 days** to register. The effective date of registration is the first day of the month **after** the month the threshold was breached, unless using the forward-look test in which case it's the date the expectation arose.

Penalty for late registration is a percentage of the VAT that should have been charged between the effective date and the actual registration date — 5% to 15%, capped at £400 minimum if late, uncapped by percentage.

## Voluntary registration (below £90k)

Worth considering when:

- The user's customers are mostly VAT-registered businesses (B2B) — they reclaim the VAT so it's invisible to them.
- The user has significant input VAT to reclaim (expensive equipment, rent on a commercial lease with VAT).
- The business wants the appearance of scale (some clients require suppliers to be VAT-registered).

Usually not worth it when:

- Customers are the public or small unregistered businesses (B2C) — adding VAT makes the user 20% more expensive overnight.
- Input VAT is negligible (services-only, no equipment, no VAT-charged rent).

The flat-rate scheme can make voluntary registration more attractive — see `schemes.md`.

## VAT1 — new registration (online service)

### Service URL

`https://www.tax.service.gov.uk/register-for-vat`

### What the user needs

- Government Gateway ID (personal — set up via `hmrc-gateway-auth` if they don't have one).
- Business details: legal name, trading name if different, registered office, business address if different, SIC code / nature of business.
- National Insurance number of the sole trader / main director.
- Unique Taxpayer Reference (UTR) for the business (company UTR for Ltd, personal UTR for sole trader).
- Company number (for Ltd), date of incorporation.
- Bank account details for VAT refunds.
- Estimated turnover and expected VAT taxable turnover for the next 12 months.
- Reason for registration: compulsory threshold, forward-look, voluntary, or transfer of going concern.
- Choice of VAT scheme: standard, flat-rate, cash accounting, annual accounting (can change later via VAT484).
- Effective date of registration — see below.

### Effective date choice

This matters because the user charges VAT from this date onwards and can reclaim input VAT from this date onwards.

- **Compulsory, rolling test:** first day of the month after the month the threshold was breached. HMRC will reject an earlier date.
- **Compulsory, forward-look:** the date the expectation arose (usually the date the contract was signed).
- **Voluntary:** any date up to 4 years in the past (useful for reclaiming historic input VAT on pre-trading expenses) or any date in the next 30 days. Pre-dating is only useful if the user kept VAT receipts — otherwise pick today.

### Steps (browser, API-unavailable)

1. **Open the service URL in a fresh tab** via `tabs_create_mcp`. Reject analytics cookies.
2. **Sign in** via Government Gateway when prompted. Pause for the user to enter password and 2FA — never type credentials yourself.
3. **"Are you registering for VAT on behalf of a business?"** — answer appropriately (usually "yes" for the business owner).
4. **Select registration reason** — compulsory (rolling), compulsory (forward-look), voluntary, transfer of going concern, or overseas business.
5. **Enter business details** — name, address, SIC code, UTR, company number. The form cross-checks against Companies House for Ltd companies.
6. **Effective date** — enter per the rules above. The form will validate against the threshold test if compulsory.
7. **Estimated turnover** — for the next 12 months. Be conservative but realistic; significant under-estimation can be flagged later.
8. **Scheme choice** — standard unless the user has explicitly asked for flat-rate / cash accounting / annual accounting. See `schemes.md` for trade-offs.
9. **Bank details** for refunds.
10. **Review and submit.** Pause with `AskUserQuestion` — show the effective date, estimated turnover, chosen scheme. Get explicit confirmation.
11. **Capture the reference number** from the confirmation page (format varies; often `VAT-XXXXXXXX`).
12. Tell the user: registration submitted, VAT number will arrive by letter and in the VAT Online account within 30 days (often 10-15 working days), they should start charging VAT from the effective date even if the number hasn't arrived yet (quote it as "VAT registration pending" on invoices).

## VAT1A — EU distance sellers

Mostly obsolete post-Brexit for Great Britain. Still relevant for:

- Northern Ireland businesses selling goods to EU consumers over the EU distance-selling threshold (Windsor Framework).
- Non-UK businesses selling into the UK from outside.

For GB businesses, the replacement is the One Stop Shop (OSS) operated by EU member states, or UK VAT registration under the normal VAT1 if selling into the UK.

If the user specifically asks about VAT1A, confirm the NI or non-UK context before proceeding. Otherwise redirect to VAT1.

## VAT2 — add a partner to a partnership

Used only for partnerships (not Ltd companies, not sole traders). Lists all partners under the partnership's VAT registration. File whenever partners join or leave.

The VAT2 form is a paper-style online form at `www.gov.uk/government/publications/vat-registration-partnership-details-vat2`. Download the PDF, the user fills it in (or Claude drafts it from their details), then they upload through the VAT Online account's "send a message" function, or post it. There is no API equivalent.

Fields are minimal: partnership name, VRN, each partner's full name, date of birth, NI number, home address, date joined.

## Post-registration

Once the VRN arrives:

- Run `hmrc-gateway-auth` to enrol the VRN for MTD if not already enrolled. MTD is mandatory — returns must come through the API.
- The first return period is usually a "stub" — e.g. registered on 15 May, first period might be 15 May to 31 July, then quarterly thereafter.
- Call `GET /obligations` on the MTD VAT API to confirm the first period key and due date.
