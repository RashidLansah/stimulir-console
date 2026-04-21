# Address changes (AD01, CH01, CH03, PSC04)

All four forms share the same address-entry layout. Re-read the "Duplicate address display" and "The cascade link" sections in `SKILL.md` before filing — they apply everywhere.

## AD01 — Change of registered office

1. From the WebFiling company overview, choose **"Change of registered office address (AD01)"**.
2. Enter the new address across the fields. Follow the split rules in SKILL.md — don't repeat the number in two fields.
3. Set **Country** to `England` (value `GB-ENG`), `Wales`, `Scotland`, or `Northern Ireland` as appropriate. For London companies it's almost always `England`.
4. Tick the **Section 86(2) Companies Act 2006** declaration ("this is an appropriate address"). Use `computer.left_click` on the checkbox — `form_input` with a boolean sometimes fails on this widget.
5. **Decline PROOF** on the follow-up screen unless the user wants it.
6. Review summary → confirm with the user → submit.
7. Filing reference has the form `#115-XXXXXX`. Capture it.
8. Verify on the public register in a separate tab: `find-and-update.company-information.service.gov.uk/company/<NUMBER>` — the new address should appear under "Registered office address" within minutes.

### Worked example — Stimulir (first AD01 had the duplicate bug, second corrected it)

| Field | Broken (displayed "66, Paul Street...") | Correct |
|-------|------------------------------------------|---------|
| Building name or number | `66` | *(blank)* |
| Address line 1 | `66 Paul Street` | `66 Paul Street` |
| Address line 2 | *(blank)* | *(blank)* |
| Town | `London` | `London` |
| Country | England | England |
| Postcode | `EC2A 4NA` | `EC2A 4NA` |

Both worked legally, but only the second displayed cleanly on the register. When unsure, leave "Building name or number" blank and put the full street address in "Address line 1".

### Worked example — TD Labs (avoided the bug upfront by splitting properly)

| Field | Value |
|-------|-------|
| Building name or number | `Office 18659` |
| Postcode | `E6 2JA` |
| Address line 1 | `182-184 High Street North` |
| Address line 2 | `East Ham` |
| Town | `London` |
| Country | England |

Displayed as `Office 18659 182-184 High Street North, East Ham, London, England, E6 2JA` — no duplication.

## CH01 — Change of director's details (service address variant)

**Before filling anything, check for the cascade-link banner:**

> The correspondence address is currently linked to the registered office. Entering an address will break this link.

If you see that and the displayed address already matches what the user wants, **cancel the form**. Filing it would unlink the cascade and force CH01 on every future move.

If the user genuinely wants the director's correspondence address to be different from the registered office (common when the director wants their home address kept private while the registered office is a business location):

1. Select the director from the list on the WebFiling dashboard.
2. Choose **"Change of director's details (CH01)"**.
3. Set the effective date (usually today).
4. Fill only the section being changed. For service-address-only changes, leave name/occupation/nationality/DOB untouched.
5. Enter the new service address using the same field-split rules as AD01.
6. Tick the declaration, decline PROOF, review, confirm with user, submit.
7. Reference format `#115-XXXXXX`. Verify on the public register under the director's "Correspondence address" section.

CH03 (secretary) follows the identical flow.

## PSC04 — Change of individual PSC's details

Same cascade-link pattern as CH01. On the PSC04 form:

- If the form offers a **"No change"** radio preselected and the displayed correspondence address matches the target, that confirms the cascade is active and no filing is needed. Exit without submitting.
- If you need to break the cascade deliberately, pick "Change" and enter the new address with the same field-split rules.
- Declaration checkbox, decline PROOF, review, confirm, submit.

## Post-filing verification checklist

For every address change:

- Registered office address on the public register matches (AD01)
- Director's correspondence address matches (CH01 filed *or* confirmed it cascades from the new registered office)
- PSC correspondence address matches (PSC04 filed *or* confirmed it cascades)
- Filing references captured in the reply to the user
- If you skipped CH01/PSC04 intentionally, explain *why* to the user — they might otherwise think you forgot
