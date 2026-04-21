# VAT reverse charge (CIS domestic, B2B imported services)

Reverse charge means the **recipient** accounts for the VAT instead of the supplier. The supplier invoices without VAT; the recipient self-declares both the output VAT (Box 1) and the input VAT (Box 4) — usually netting to zero. It's an anti-fraud mechanism in some sectors and a cross-border simplification in others.

Two regimes matter most for UK businesses:

- **CIS domestic reverse charge** — construction industry, since 1 March 2021.
- **General B2B reverse charge** — for services imported from overseas suppliers.

## CIS domestic reverse charge

### When it applies

All of:

1. Both parties are **VAT-registered**.
2. Both parties are **registered for CIS** (Construction Industry Scheme).
3. The supply is a **construction service** within CIS scope (see the CIS manual — includes site preparation, demolition, construction, alterations, repairs, decorating; excludes professional work like architecture and surveying).
4. The recipient is **not** the end user (end user = the party that will occupy or own the building). End users report themselves as such to the supplier.
5. The supply is **standard-rated or reduced-rated** (zero-rated supplies like new-build residential are out).

If any of these fails, normal VAT rules apply — supplier charges VAT as usual.

### End-user and intermediary carve-outs

- **End user** — VAT-registered customer that uses the construction services for its own business or occupies the building. Normal VAT applies. The customer must notify the supplier in writing that they're the end user.
- **Intermediary supplier** — connected to the end user (same corporate group, or landlord/tenant). Treated as end user for these purposes.

If the user is a subcontractor working for a main contractor who is themselves going to invoice the site owner, the subcontractor → main contractor invoice is reverse-charge; the main contractor → site owner invoice is normal VAT (site owner is end user).

### Bookkeeping treatment for the supplier (subcontractor)

- Invoice without VAT.
- Add a clear statement: *"Reverse charge: customer to account for the VAT to HMRC."*
- Also include the VAT rate that would have applied (usually 20%) for reference.
- Record the sale in Box 6 (net sales ex-VAT) but **not** in Box 1 (no output VAT on this invoice).

### Bookkeeping treatment for the recipient (main contractor)

- Post the purchase invoice with a reverse-charge VAT code (Xero: "Domestic Reverse Charge @ 20% (VAT on Expenses)"; QuickBooks and FreeAgent have equivalents).
- The accounting system auto-generates:
  - Box 1 entry: output VAT at the rate the supply would have attracted.
  - Box 4 entry: input VAT at the same amount (usually — subject to partial exemption).
  - Box 7 entry: the net value of the purchase.
- Net cash impact: zero (the output VAT and input VAT cancel).

### Common error — manual journal on top of the reverse-charge code

The VAT code alone is enough. If the bookkeeper also posts a manual journal to "balance" the reverse charge, Box 1 and Box 4 double-count. This is the most common reverse-charge reconciliation bug — see `vat-reconciliation.md`.

## General B2B reverse charge (imported services)

### When it applies

- Supplier is **outside the UK** (post-Brexit: outside GB; NI has different rules for goods).
- Customer is a **UK VAT-registered business**.
- Supply is a **service** (goods from overseas are handled by import VAT / postponed VAT accounting — different regime).
- The "place of supply" rules put the supply in the UK — generally the case for B2B services where the customer is UK-based.

Common examples: SaaS subscriptions from US / EU vendors (Stripe, AWS, Slack, Figma, Google Workspace), marketing services from overseas agencies, freelance developers based outside the UK.

### Bookkeeping treatment for the UK customer

- The overseas supplier's invoice has no VAT (correctly).
- Post the bill using a reverse-charge VAT code (in Xero: "Reverse Charge Expenses (20%)").
- Auto-generates:
  - Box 1: output VAT (20% of net).
  - Box 4: input VAT (20% of net — or the partial-exemption recoverable portion).
  - Box 6: net value (yes, Box 6 — HMRC wants the notional sale value recorded as well).
  - Box 7: net value.

Unlike CIS, Box 6 is also affected for B2B imported services. That's because HMRC views the reverse charge as the customer making a deemed supply to themselves.

### Worked example

US vendor invoices £1,000 for SaaS.

- Box 1: £200 (output VAT at 20%)
- Box 4: £200 (input VAT at 20%)
- Box 6: £1,000 (deemed sale)
- Box 7: £1,000 (purchase)
- Net VAT impact: zero.

If the user is fully taxable, Box 4 reclaims fully. If partially exempt, Box 4 is restricted by the recovery rate — Box 1 is still the full £200.

## Other less-common reverse charges

- **Mobile phones and computer chips** — domestic reverse charge for transactions over £5,000 between UK VAT-registered businesses.
- **Gold** — investment-grade gold reverse-charged.
- **Wholesale gas and electricity** — between VAT-registered traders.
- **Emissions allowances** — between VAT-registered businesses.
- **Telecommunications services** between wholesale providers.

If the user's business is in any of these sectors, check whether the reverse-charge regime applies to specific transactions. Most small businesses don't encounter these.

## Checking if a specific transaction is reverse-charge

Ask:

1. Is the supplier VAT-registered (or would they be if in the UK)?
2. Is the customer VAT-registered?
3. What sector is the supply (construction, specific named sectors, cross-border services)?
4. Is the customer an end user (CIS only)?
5. Where is the place of supply (for cross-border)?

If unsure for a non-trivial amount, err on the side of reverse charge. Over-applying reverse charge is usually revenue-neutral (same VAT both ways). Under-applying means the supplier may have under-charged VAT and face a clawback.

## VAT code configuration check

Before the first return in which a user has reverse-charge transactions, verify the accounting system has the right codes:

- **Xero:** "Domestic Reverse Charge @ 20% (VAT on Expenses)" and "Reverse Charge Expenses (20%)" as separate codes.
- **QuickBooks:** "Domestic Reverse Charge CIS (0%)" on sales, "Reverse Charge CIS (20%)" on purchases for construction; "RC Services" for imported services.
- **FreeAgent:** "EC/Reverse Charge Services" code (despite the legacy name, works post-Brexit).

Spot-check one invoice's VAT posting to confirm it hits the right boxes. Reconcile as usual before submission.
