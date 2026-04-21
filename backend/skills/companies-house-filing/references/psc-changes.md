# Person with Significant Control (PSC) filings

Every UK company is required to keep a PSC register. The WebFiling forms for individuals, corporate entities, and other registrable persons all follow a similar shape. PSC04 (change of individual PSC details) is covered in `address-changes.md` for the common service-address scenario.

## What is a PSC?

An individual or entity that:

- Directly or indirectly owns more than 25% of the shares, or
- Directly or indirectly holds more than 25% of the voting rights, or
- Has the right to appoint or remove a majority of directors, or
- Otherwise exercises significant influence or control

Most small single-director companies have the director as the sole PSC.

## PSC01 — Notice of individual PSC

Use when an individual becomes a PSC (new company incorporation captures this at incorporation; PSC01 is for changes during the company's life — e.g. a shareholder crossing the 25% threshold).

Fields:
- Date the person became a PSC
- Full name, DOB, nationality, country of residence, service/correspondence address, usual residential address (private)
- **Nature of control** — tick one or more:
  - Ownership of shares: 25%-50% / 50%-75% / 75%+
  - Voting rights: same bands
  - Right to appoint/remove directors
  - Significant influence or control
- Declaration that the statutory notice under section 790D was given and the one-month reply window has passed

Review, confirm with user, submit. Reference `#115-XXXXXX`.

## PSC02 — Notice of relevant legal entity (RLE)

When the PSC is a company rather than an individual — typically a holding company or corporate shareholder. Key additional fields:

- RLE's registered name and number
- Whether it's incorporated in the EEA
- Whether it's subject to UK market disclosure rules

Nature-of-control tickboxes are the same as PSC01.

## PSC03 — Notice of other registrable person

Rare: used when control rests with a trust, partnership, or government body that doesn't have legal personality. Walk the user through each field carefully.

## PSC04 — Change of individual PSC details

Covered for address changes in `address-changes.md`. For non-address changes (name, nationality, country of residence, nature of control):

1. Pick the PSC from the company overview.
2. **"Change of individual PSC details (PSC04)"**.
3. Effective date of change.
4. Populate only the field that changed — leave others blank.
5. If nature-of-control bands change, tick the new band and untick the old.
6. Declaration, confirm with user, submit.

Remember: if the PSC's correspondence address is linked to the registered office and you're updating the registered office, the cascade handles it automatically — see `../SKILL.md`.

## PSC05 — Change of RLE details

Same pattern as PSC04 but for an RLE PSC.

## PSC06 — Change of "other registrable person" details

Same pattern for PSC03-style entities.

## PSC07 — Notice of ceasing to be a PSC

Use when an individual, RLE, or other registrable person stops being a PSC — e.g. they sell shares below the 25% threshold, resign as director, or die.

1. Pick the PSC from the company overview.
2. **"Notice of ceasing to be a PSC (PSC07)"**.
3. Date they ceased.
4. Confirm with user, submit.

The PSC moves from "Active" to "Ceased" on the public register. Historical records persist.

## What shows on the public register

- Individual PSC: name (including former names if declared), month and year of birth (never day), nationality, country of residence, service address, nature of control
- **Full DOB and usual residential address are always private**
- RLE PSC: full company name and number, registered office, nature of control
- All ceased PSCs remain visible with their ceased date

## Common traps

- **Threshold changes that didn't happen** — don't file PSC04 speculatively. The change must have genuinely occurred.
- **Forgetting the statutory notice** — before someone is recorded as a PSC, the company must serve a section 790D notice and give them one month to reply. PSC01 asks you to declare this was done. For single-director companies where the director is the PSC, the notice is effectively self-served and the declaration is made on submission.
- **Missed PSC statements** — if the company has no PSC, no reasonable cause to believe there's one, etc., there are statutory statements (PSC08-PSC09) that need filing instead of a PSC01. WebFiling exposes these under "PSC statements". Ask the user whether they're in a "has PSC" or "no PSC / investigating" state before assuming.
