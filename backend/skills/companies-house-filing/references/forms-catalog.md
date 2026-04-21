# WebFiling forms catalogue

Comprehensive list of the form codes you'll see on WebFiling, what each does, which reference covers it in detail, and whether there's a filing fee. Use this as a lookup when the user mentions a code or when you need to map intent to a form.

## Address and office

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| AD01 | Change of registered office address | Free | address-changes.md |
| AD02 | Notification of Single Alternative Inspection Location (SAIL) | Free | forms-catalog.md (below) |
| AD03 | Change of location of company records to SAIL | Free | forms-catalog.md |
| AD04 | Change of location of company records to registered office | Free | forms-catalog.md |

## Officers (directors and secretaries)

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| AP01 | Appointment of a director | Free | officer-changes.md |
| AP02 | Appointment of a corporate director | Free | officer-changes.md |
| AP03 | Appointment of a secretary | Free | officer-changes.md |
| AP04 | Appointment of a corporate secretary | Free | officer-changes.md |
| TM01 | Termination of appointment of a director | Free | officer-changes.md |
| TM02 | Termination of appointment of a secretary | Free | officer-changes.md |
| CH01 | Change of director's details | Free | address-changes.md (addresses) / officer-changes.md (non-address) |
| CH02 | Change of corporate director's details | Free | officer-changes.md |
| CH03 | Change of secretary's details | Free | address-changes.md / officer-changes.md |
| CH04 | Change of corporate secretary's details | Free | officer-changes.md |

## PSC (Persons with Significant Control)

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| PSC01 | Notice of individual person with significant control | Free | psc-changes.md |
| PSC02 | Notice of relevant legal entity (RLE) PSC | Free | psc-changes.md |
| PSC03 | Notice of other registrable person | Free | psc-changes.md |
| PSC04 | Change of individual PSC details | Free | address-changes.md / psc-changes.md |
| PSC05 | Change of RLE details | Free | psc-changes.md |
| PSC06 | Change of other registrable person details | Free | psc-changes.md |
| PSC07 | Notice of ceasing to be a PSC | Free | psc-changes.md |
| PSC08 | Notification of PSC statements | Free | psc-changes.md |
| PSC09 | Update to PSC statements | Free | psc-changes.md |

## Shares

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| SH01 | Return of allotment of shares | Free | share-allotment.md |
| SH02 | Notice of consolidation, subdivision, redenomination, or redesignation of shares | Free | share-allotment.md |
| SH03 | Return of purchase of own shares | Free | — |
| SH06 | Notice of cancellation of shares | Free | share-allotment.md |
| SH19 | Statement of capital (standalone update) | Free | — |

## Name

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| NM01 | Change of name by special resolution | £8 | name-change.md |
| NM02 | Change of name by means provided for in articles | £8 | name-change.md |
| NM03 | Change of name by directors' resolution | £8 | name-change.md |
| NM04 | Change of name conditional on event | £8 | name-change.md |
| NM05 | Notice of change of name by other means | £8 | name-change.md |
| NM06 | Application to change name | £8 | name-change.md |

## Annual filing

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| CS01 | Confirmation statement | £13 | confirmation-statement.md |
| Accounts | Annual accounts (varies by company size) | Free on WebFiling for small/micro | — |

## Charges (mortgages, debentures)

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| MR01 | Particulars of a charge | £15 | — |
| MR02 | Particulars of a charge subject to which property has been acquired | £15 | — |
| MR04 | Statement of satisfaction in full or in part | Free | — |
| MR05 | Statement that part of the property charged has been released from the charge | Free | — |

## Resolutions

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| RES01 | Ordinary resolution | Free | — |
| RES15 | Special resolution (often bundled with the affected form) | Free | — |

## Striking off / restoration

| Code | What it does | Fee | Detailed reference |
|------|--------------|-----|--------------------|
| DS01 | Application to strike off (voluntary dissolution) | £33 paper / £8 online | — |
| DS02 | Withdrawal of strike-off application | Free | — |

## Also available

| Code | What it does | Fee | Notes |
|------|--------------|-----|-------|
| IN01 | Incorporation | £50 online / £71 same day | Faster via a formation agent in practice |
| Registered email address change | Update REA under the ECCTA regime | Free | Separate service, not WebFiling. See registered-email.md |

## Brief notes on less-documented forms

### AD02 — SAIL (Single Alternative Inspection Location)

Nominates a secondary location where the company's statutory registers can be inspected. Useful when the registered office is virtual and actual records live at an accountant's or solicitor's office. Enter the SAIL address using the same field-split rules as AD01.

### AD03 / AD04 — Move records between registered office and SAIL

Companies must declare which specific registers live at the SAIL vs the registered office. AD03 moves a register to SAIL; AD04 moves it back. Tick which registers (members, directors, secretaries, etc.) are moving.

### SH19 — Statement of capital standalone update

Rare — usually capital is updated as a byproduct of SH01/SH02/SH06/CS01. SH19 exists for standalone corrections.

### MR01-MR05 — Charges

Recording, discharging, or amending mortgages and debentures over company assets. Out of scope for a typical small-company housekeeping session; escalate to a solicitor for anything non-trivial (charges have strict 21-day filing windows).

### DS01 — Strike-off / dissolution

Voluntary application to have a company struck off the register. Strict preconditions (no trading for 3 months, no pending legal actions, etc.). Before filing, walk the user through the Companies House guidance on eligibility — a wrongly-filed DS01 is a criminal offence.

## Finding the right form from user intent

| If the user says... | File... |
|---------------------|---------|
| "Change my company address" | AD01 (registered office) first. Confirm whether director/PSC correspondence also needs updating — usually cascades automatically. |
| "Add a director" | AP01 |
| "Remove a director" | TM01 |
| "Change my director's address" | Check cascade link first. If distinct address needed, CH01. |
| "New share issue" | SH01 |
| "Annual filing" or "confirmation statement due" | CS01 |
| "Change company name" | NM01 |
| "Update registered email" | REA (separate service, see registered-email.md) |
| "Close the company" | DS01, but pause and check eligibility first |
| "New shareholder bought 30% of the company" | AP01 if they're also a director, PSC01 if over 25%, CS01 at next review to update shareholder list |
