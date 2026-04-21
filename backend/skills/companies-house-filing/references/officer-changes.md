# Officer appointments, terminations, and non-address detail changes

Covers **AP01** (appoint director), **AP02** (appoint corporate director), **AP03** (appoint secretary), **AP04** (appoint corporate secretary), **TM01** (terminate director), **TM02** (terminate secretary), and the non-address portions of **CH01-CH04**.

These are less frequently tested end-to-end than the address-change forms, so rely on the on-screen guidance at each step and screenshot anything unclear for the user to review.

## Before starting any appointment filing

Collect from the user *before* touching the form:

- Full legal name (title, forenames, surname, any former names used in the last 20 years for business purposes)
- Date of birth (day, month, year) — the full DOB is stored privately at Companies House; only month/year shows on the public register
- Occupation
- Nationality
- Country of residence
- Service address (the correspondence address shown publicly) — defaults to linked-to-registered-office; see "cascade link" in `../SKILL.md`
- Usual residential address — **private**, never shown publicly, but required by statute. Ask the user carefully and never read it back in public output.
- Signed consent — the person being appointed must have given written consent. WebFiling asks you to confirm this on their behalf.

## AP01 — Appoint a director

1. From the company overview, choose **"Appointment of a director (AP01)"**.
2. Effective date — the actual date they became a director. Can be today or earlier (up to the date of the filing). Can't be in the future.
3. Personal details — full name, DOB, nationality, country of residence, occupation.
4. Service (correspondence) address — by default **"The same as the registered office address"** is preselected. Keep this preselection unless the user wants the director's home address kept private via a different service address.
5. Usual residential address — always required. Never gets shown publicly. Can tick "Same as service address" only if the person genuinely lives at the service address.
6. Consent declaration — tick to confirm the person has given written consent to act.
7. Review summary → confirm with user → submit.
8. Reference format `#115-XXXXXX`. Verify on the public register under "People" → "Officers".

Registration shows up on the public register within a few minutes usually, though occasionally up to 24 hours during high-load periods.

## AP03 — Appoint a secretary

Same flow as AP01 but the person is being appointed as company secretary rather than director. Small UK limited companies are not required to have a secretary, so this is rarer. Date of birth is still collected but no nationality/occupation/residence fields — secretary details are lighter than director.

## AP02 / AP04 — Corporate director / secretary

When the officer being appointed is a company rather than an individual. The form asks for the appointed company's name, number, registered office, and EEA/non-EEA classification instead of personal details. Less common; pause and walk the user through each field.

## TM01 — Terminate appointment of a director

1. From the company overview, choose the director being removed, then **"Termination of a director (TM01)"**.
2. Date of termination — must be on or before today.
3. Review summary → confirm with user → submit.

That's it. No declarations beyond the standard submission. Reference format `#115-XXXXXX`. On the public register the director moves from "Active" to "Resigned".

**Common mistake**: if a director is moving to another role or their appointment is continuing under changed terms, TM01 is not the right form. TM01 is for *ceasing to be a director* — e.g. resignation, removal, death.

## TM02 — Terminate appointment of a secretary

Same pattern as TM01, for secretaries.

## CH01 / CH03 — Non-address detail changes

Covered in `address-changes.md` for the address variant. For non-address changes (name change on marriage, change of occupation, nationality, residence country):

1. From the company overview, pick the director/secretary, choose **"Change of director's details (CH01)"** or **"Change of secretary's details (CH03)"**.
2. Effective date of change.
3. Leave every field you're not changing blank — WebFiling treats blank as "no change". Only populate the field being updated.
4. For name changes, enter the **new** full name and tick the "former name" box if the previous name should be shown as a former name on the register.
5. Review, confirm with user, submit.

CH01 does **not** let you change the DOB — if a DOB was filed wrong, that's a RP04 (correction) route, which WebFiling doesn't handle. Escalate to paper filing or Companies House contact centre.

## What the public register will show

- **Active** officers appear under "People" → current officers
- **Resigned** officers stay on the register permanently but move to a "Former officers" list
- **Full DOB is never public** — only month and year
- **Usual residential addresses are never public** (except in the rare case of a court order)

Always verify each filing on the public register before reporting completion.
