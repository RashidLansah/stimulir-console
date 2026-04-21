# VAT domestic reverse charge link

CIS status is the principal trigger for the **VAT domestic reverse charge (DRC) for construction services**. If you're doing CIS for a contractor, check DRC applicability in the same conversation — they're operationally coupled even though the filings go to different HMRC systems. This reference is a cross-pointer, not a full DRC walkthrough. For the full treatment use a dedicated VAT skill.

## What is VAT DRC for construction

Since 1 March 2021, construction services between VAT-registered businesses that are **within the scope of CIS** are subject to the domestic reverse charge:

- **Supplier** (subcontractor) invoices **without VAT**.
- **Customer** (contractor) accounts for the VAT in their own VAT return — both as output tax and input tax (so net nil, but both legs reported).
- The supplier shows "reverse charge: customer to pay the VAT to HMRC" on the invoice.

The scheme stops subcontractors charging VAT that main contractors might never remit — it shifts the accountability up the chain.

## When DRC applies — the four conditions (all must be true)

1. The supply is a **construction service** in scope of CIS.
2. The supply is standard-rated or reduced-rated for VAT.
3. Both parties are **UK VAT registered**.
4. Both parties are **CIS-registered** (either as contractor or subcontractor).
5. The customer is **not an end user** or an **intermediary supplier**.

Failing any one means normal VAT rules apply — supplier charges VAT, customer reclaims normally.

## When DRC does NOT apply (common exclusions)

- **End-user rule** — if the customer is the end-user of the construction (e.g. a property developer building for their own sale or use, or a building owner commissioning work for themselves), they must give the supplier an **end-user certificate** in writing. The supplier then charges VAT normally.
- **Zero-rated supplies** (e.g. new-build dwellings) — DRC only applies to standard/reduced-rated work.
- **Supplies to non-VAT-registered customers** — normal VAT rules (often meaning no VAT charged at all if neither is registered).
- **Supplies between connected companies** in specific scenarios.
- **Employment agency supplies** of staff — treated as labour supply, not CIS construction.

## The link to this CIS skill

Whenever you onboard a new subcontractor in `subcontractor-verification.md`, note whether they are **VAT registered**. If yes, every invoice from them needs DRC treatment unless an end-user certificate exists. Flag this to the user once:

> `<SUB_NAME>` is CIS-registered and VAT-registered. Their invoices to you should carry the domestic reverse charge — no VAT on the invoice, you account for it on your VAT return. If you're buying construction as an end user (e.g. for your own property), issue them an end-user certificate so they invoice with VAT instead.

This saves the very common scenario where a subcontractor invoices with VAT, the contractor reclaims it, and later HMRC challenges the VAT position.

## CIS300 vs VAT return — they're separate

- CIS300 reports CIS deductions (labour-only figures, ex-VAT).
- VAT return reports VAT under DRC (both sides for the customer).
- Never combine or confuse — they're different HMRC teams, different systems, different deadlines.

The CIS300's `grossPaid`, `materials`, `labour`, `deduction` fields are all **ex-VAT**. VAT treatment is out of scope for CIS300 and belongs on the VAT return.

## Practical interaction with this skill

When processing a CIS300 month, the contractor's accounting software should separately:

1. Calculate CIS deduction on labour (this skill).
2. Apply DRC on the VAT side (VAT skill).
3. Pay the subcontractor the net (gross − CIS − any VAT if DRC doesn't apply).

If the software handles both, confirm the VAT DRC flag is on each subcontractor record. If you're driving the CIS manually and the VAT is handled elsewhere, just flag any mismatches you see on invoices (e.g. a VAT-registered CIS subcontractor charging VAT without an end-user certificate in place).

## Escalation to a VAT skill

If the user needs to:

- Submit a VAT return showing DRC,
- Write an end-user certificate,
- Move a supplier in/out of DRC treatment,
- Handle a mixed supply (part construction, part not),

hand off to the dedicated VAT skill. This CIS skill stops at flagging the DRC applicability — it doesn't file VAT.
