---
name: ixbrl-tagging
description: Tag UK statutory accounts and corporation-tax computations with iXBRL against the FRC 2023 taxonomy suite (FRS 101, FRS 102, FRS 102 Section 1A, FRS 105 micro) and the HMRC CT taxonomy, producing XHTML that passes Companies House and HMRC validators. Use to tag accounts, pick the right taxonomy, fix validation errors, or prepare tagged computations for a CT600. Trigger on "iXBRL", "inline XBRL", "tag accounts", "FRS 102", "FRS 102 Section 1A", "FRS 101", "FRS 105 micro", "FRC taxonomy", "DPL", "minimum tagging list", "MTL", "full tagging", "XBRL schema", "full accounts for Companies House", "CT600 computations", "tagged computations", "iXBRL validation errors", "Arelle", "fact-dimension mismatch". Also trigger on "accounts got rejected by HMRC" or "Companies House won't accept the XHTML". Do not use for Companies House web-form filings (see companies-house-filing), for CT600 submission (see corporation-tax), or for IFRS-tagged large-company accounts.
---

# iXBRL Tagging

## What this skill does

Produce a tagged iXBRL document — a single XHTML file with embedded `<ix:*>` elements — that represents UK statutory accounts and/or a corporation-tax computation and satisfies the schema and business-rule checks run by **HMRC's Corporation Tax Online** service and **Companies House's** full-accounts ingestion. The output of this skill is the file; actual submission is handled by other skills (`corporation-tax` for CT600 + accounts + computations to HMRC, `companies-house-filing` for accounts to Companies House).

Self-built iXBRL tagging is non-trivial. Most accountants use commercial tools (TaxCalc, Digita, IRIS, CCH, FreeAgent, Xero Tax). This skill is appropriate when you're either (a) building one of those tools, (b) fixing output from one, (c) debugging a rejection, or (d) filing a micro-entity where the tag surface is small enough to handle by hand.

## When to use which taxonomy

Pick by company size and reporting standard. Full thresholds and the exact entry-point URIs in `references/taxonomy-selection.md`.

- **FRS 105** — micro-entity. Smallest tag set, strictest presentation rules (no deferred tax, no revaluation, minimal directors' report). Most one-person Ltds fall here.
- **FRS 102 Section 1A** — small companies. Reduced disclosures, medium tag set.
- **FRS 102 (full)** — medium and large companies that don't use IFRS.
- **FRS 101** — reduced-disclosure framework for subsidiaries of IFRS groups.
- **IFRS** — listed companies and some large groups. **Out of scope for this skill** — the IFRS taxonomy is maintained by the IFRS Foundation, not the FRC, and small/micro filers never use it.

Never pick a taxonomy "heavier" than the company qualifies for. An FRS 105 micro filed as FRS 102 Section 1A will be rejected for inconsistent presentation even though the tags technically exist. The size test (turnover, balance-sheet total, average employees — two of three, two years running) governs.

## Core workflow

Every tagging job follows the same skeleton. Specifics per taxonomy and per fact type are in `references/`.

1. **Confirm the reporting entity and period.**
   - Company number (8 digits, possibly with a leading letter for Scotland/NI).
   - Period start and period end (exact dates). A 366-day period for a leap-year-straddling set is an easy trip — see below.
   - Reporting currency — almost always GBP, tagged as ISO 4217 `GBP`. Check before assuming.

2. **Pick the taxonomy entry point.** One entry point per document. See `references/taxonomy-selection.md` for the exact schema reference URI (e.g. `https://xbrl.frc.org.uk/FRS-102/2023-01-01/FRS-102-2023-01-01.xsd`). The entry point goes into `<link:schemaRef xlink:href="..."/>` inside the iXBRL header.

3. **Decide Full Tagging vs Minimum Tagging List (MTL).**
   - HMRC's **Minimum Tagging List** is the bar for *computations and accounts submitted with a CT600*. Tag at least every item on the MTL that appears in the accounts. See `references/minimum-tagging-list.md`.
   - **Full Tagging** (tag every disclosable fact, including the detailed profit and loss) is optional for filing but increasingly demanded by audit firms and some lenders. Companies House's full-accounts filing requires tags for the detailed P&L if one is presented — see `references/core-tagging-patterns.md`.
   - FRS 105 has a very small mandatory tag set — effectively the balance-sheet totals, basic P&L lines, and a few directors' details. MTL and Full Tagging converge for micros.

4. **Map facts to tags.** For each number, date, narrative, or dimension value in the source document, find the concept QName in the chosen taxonomy. Apply the right context (period or instant), unit (currency, shares, pure), decimals, and sign. The 40-60 core tags that cover 80% of a typical small-company set are in `references/core-tagging-patterns.md`. Computation-specific tags (taxable profit, capital allowances, marginal relief, losses carried forward) in `references/ct-comp-tags.md`.

5. **Build the XHTML.** Start from a valid XHTML 1.0 Strict skeleton. Declare the iXBRL namespaces in `<html>`. Put `<ix:header>` (with `<ix:hidden>`, `<ix:references>`, `<ix:resources>`) at the top. Tag facts inline using `<ix:nonFraction>`, `<ix:nonNumeric>`, `<ix:numerator>/<ix:denominator>` (fractions — rare), and `<ix:tuple>` (tuples — rare in UK GAAP). Sample skeletons and fact examples in the references.

6. **Validate before you ship.** Run **Arelle** (open-source, Python) or an equivalent tool against the FRC taxonomy package and the HMRC validation module. See `references/tooling.md`. Fix every error and every warning that looks structural. Common failures catalogued in `references/validation-errors.md`.

7. **Hand off.** The tagged file is now suitable for attachment to a CT600 (via `corporation-tax`) or upload to Companies House's full-accounts route (via `companies-house-filing`). Both services re-validate on ingest — an Arelle pass is *necessary but not sufficient*; HMRC's CT-Online validator has extra rules.

## Cross-cutting principles (read these before tagging anything)

### Context — period must match exactly

Every fact needs a `contextRef`. Contexts are either **instant** (a balance-sheet date) or **period** (a P&L/cash-flow range). For a set covering 1 Jan 2024 to 31 Dec 2024:

- **Instant context** for closing balance: `<xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period>`
- **Period context** for the year: `<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period>`
- **Prior-year comparatives** need their own separate contexts.

Mismatched dates are the single most common rejection. A leap-year straddle (e.g. 1 Feb 2023 → 31 Jan 2024, 366 days) is valid but auto-generators sometimes emit 365 — always calendar-check. HMRC cross-references the period in the CT600 against the period in the tagged computations and fails silently on a one-day drift.

### Units — currency, shares, pure

- Currency amounts: `unitRef="GBP"` with `<xbrli:measure>iso4217:GBP</xbrli:measure>`.
- Share counts: `unitRef="shares"` with `<xbrli:measure>xbrli:shares</xbrli:measure>`.
- Ratios, percentages, EPS: `unitRef="pure"` with `<xbrli:measure>xbrli:pure</xbrli:measure>`.
- EPS as a currency-per-share divisor: custom divided unit — see `references/core-tagging-patterns.md`.

### Signs — don't fight the taxonomy

FRC concepts have an inherent balance (`debit` or `credit`). A concept declared as `credit` (e.g. `Turnover`) takes a **positive** value when the underlying amount is a credit in the books. Tagging a £100k turnover as `-100000` because the source doc shows it in brackets is a sign-flip error and HMRC will reject.

Classic traps:
- **Dividends paid** — the concept is typically `DividendsPaid` with debit balance; enter positive.
- **Expenses** — most expense concepts are debit; enter positive.
- **Loss after tax** — `ProfitLoss` is credit balance; a loss is negative.
- **Accumulated depreciation** — credit balance; enter positive (the `sign="-"` attribute on `<ix:nonFraction>` is for *presentation*, not for storing a negative value).

The `sign` attribute on `<ix:nonFraction>` flips the *displayed* sign while keeping the stored value positive. Use it when the rendered accounts show brackets but the underlying fact is still a positive amount. See `references/validation-errors.md` for the sign-flip vs scale-factor vs negative-value distinction.

### Nil values — tag with value 0 or omit, pick one and stay consistent

If a line item is not applicable (e.g. no exceptional items in the current year), you have two valid choices:

1. **Omit the tag entirely.** The concept isn't in the document.
2. **Tag the fact with value `0`** and attribute `xsi:nil="true"` on an empty element, *or* just `<ix:nonFraction ... >0</ix:nonFraction>`.

Do not mix approaches within one document. Pick one convention per filing and apply it across every optional line. HMRC's validator has historically been lenient on this but inconsistent tagging across comparatives has caused false-positive rejections.

### Dimensions — typed and explicit

The FRC taxonomy uses dimensions heavily: directors' names (typed dimension `DirectorNameDimension`), classes of share capital, reporting-date axis, prior-period-restated flag. A fact that takes a dimension but is missing the `<xbrldi:explicitMember>` or `<xbrldi:typedMember>` segment in its context will be rejected as a fact-dimension mismatch. See `references/validation-errors.md` — this accounts for roughly a third of real-world rejections.

### Companies House strips, HMRC keeps

**Companies House ingests the file, extracts the tags into their database, and re-renders a "pretty" HTML view** that most humans see on the public register. Your CSS, your layout, your careful typography — most of it is thrown away. The structured data survives.

**HMRC keeps the original XHTML** and presents it to reviewers as-is. Visual clarity matters here, especially for the directors' report and accounting policies narrative — reviewers read those.

Practical implication: don't over-invest in design for Companies House. Do invest in readable XHTML for HMRC.

### Schema refs vs taxonomy packages

The `<link:schemaRef>` points to a URL the validator will resolve. FRC taxonomies are hosted at `xbrl.frc.org.uk` and hash rarely. HMRC CT taxonomy at `www.hmrc.gov.uk/schemas/ct/`. Offline validators (Arelle) use **taxonomy packages** — zipped bundles with an offline resolver map. See `references/tooling.md` for where to download them.

## Per-topic references

Read only the references you need for the job:

- Which taxonomy for the entity → `references/taxonomy-selection.md`
- Day-to-day tagging recipes (the 40-60 common tags) → `references/core-tagging-patterns.md`
- CT600 computation tags (taxable profit, losses, allowances) → `references/ct-comp-tags.md`
- Rejection debugging → `references/validation-errors.md`
- Toolchain (Arelle, taxonomy packages, commercial options) → `references/tooling.md`
- HMRC Minimum Tagging List scope and application → `references/minimum-tagging-list.md`

SKILL.md plus one or two references is enough for most jobs.

## Tools expected

- **File-editing tools** — producing and iterating on the XHTML file.
- **A shell / subprocess runner** — to invoke Arelle (`python -m arelle.CntlrCmdLine ...`) and read its exit code and log.
- **Web access (optional)** — to fetch the FRC taxonomy package if not already cached locally, or to look up concept definitions on `xbrl.frc.org.uk`.
- **AskUserQuestion** — to disambiguate accounting standard, period dates, and Full vs MTL scope when the user hasn't told you.

## When not to use this skill

- **Submitting to Companies House or HMRC.** This skill produces the file; `companies-house-filing` and `corporation-tax` do the submission.
- **IFRS-tagged listed-company accounts.** Different taxonomy, different regulator (FCA/ESMA alignment), different rules. Use a commercial tool.
- **First-time filers who just want the job done.** Recommend TaxCalc, Digita, IRIS, CCH, FreeAgent, or Xero Tax. Self-tagging is an advanced path.
- **Abridged or filleted accounts that genuinely don't need tagging.** Some filings to Companies House accept un-tagged PDF; check the filing route first — see `companies-house-filing`.
- **Partnerships, LLPs, charities, pension schemes.** These have their own taxonomies (Charities SORP, LLP SORP extensions) that overlap but diverge from the core FRC suite — out of scope here.
