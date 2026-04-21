# Taxonomy selection

Pick exactly one taxonomy entry point per document. You cannot mix FRS 102 and FRS 105 tags in one file — the schema imports are disjoint and validators will reject unresolved QNames.

## Size thresholds (UK CA 2006, current as of FRC 2023 suite)

Two of three, two years running, pushes a company up a bracket.

| Bracket | Turnover | Balance-sheet total | Employees | Standard |
|---------|----------|---------------------|-----------|----------|
| Micro-entity | ≤ £632k | ≤ £316k | ≤ 10 | FRS 105 |
| Small | ≤ £10.2m | ≤ £5.1m | ≤ 50 | FRS 102 Section 1A |
| Medium | ≤ £36m | ≤ £18m | ≤ 250 | FRS 102 (full) |
| Large | > £36m | > £18m | > 250 | FRS 102 (full) or IFRS |

Note: Companies Act thresholds were uplifted by ~50% with effect for periods commencing on or after 6 April 2025. Check the period start date — a period commencing 1 Jan 2025 uses the *old* thresholds; 1 May 2025 uses the new ones. When in doubt, ask the user.

Companies that are part of an ineligible group (e.g. a subsidiary of a listed parent) may be pushed into medium/large regardless of size. Ineligibility rules are in CA 2006 s384 / s467 — if the user flags parent-company structure, verify.

## FRC 2023 taxonomy entry points

Each entry point is a URL to an `.xsd` file. Reference it via `<link:schemaRef xlink:type="simple" xlink:href="..."/>` inside `<ix:references>`.

| Standard | Entry-point URI |
|----------|-----------------|
| FRS 101 | `https://xbrl.frc.org.uk/FRS-101/2023-01-01/FRS-101-2023-01-01.xsd` |
| FRS 102 (full, including Section 1A users) | `https://xbrl.frc.org.uk/FRS-102/2023-01-01/FRS-102-2023-01-01.xsd` |
| FRS 105 (micro-entity) | `https://xbrl.frc.org.uk/FRS-105/2023-01-01/FRS-105-2023-01-01.xsd` |
| UK IFRS (where FRC extensions apply) | `https://xbrl.frc.org.uk/IFRS/2023-01-01/IFRS-2023-01-01.xsd` |

Section 1A users import the FRS 102 entry point — there is no separate Section 1A schema. You signal Section 1A election through the `EntityAccountsTypeFullOrAbbreviated` / `AccountingStandardsApplied` tags in the entity information section.

For periods starting before 1 January 2023 you need an earlier taxonomy version (2022, 2021, etc.). The FRC keeps historical versions indefinitely. Use the version current at the period *start* date, not the filing date.

## HMRC CT computational taxonomy

Tagged computations submitted with a CT600 use the HMRC detail taxonomy, imported alongside the FRC entry point.

```
https://xbrl.frc.org.uk/dpl/2023-01-01/dpl-2023-01-01.xsd        (detailed profit and loss)
http://www.hmrc.gov.uk/schemas/ct/comp-detail/2023-01-01         (CT computations)
```

Two separate schema refs in the same document is common and valid — one `<link:schemaRef>` for the FRC accounts taxonomy, a second for the HMRC computations taxonomy. See `ct-comp-tags.md` for the multi-ref skeleton.

## Example — choosing for a typical small consulting Ltd

- Turnover £<AMOUNT> (under £10.2m), 1 director, 2 employees, no group structure, year end <PERIOD_END>.
- Two of three size tests (turnover, balance-sheet, employees) under micro limits → **FRS 105**.
- If turnover or balance-sheet were between micro and small limits → **FRS 102 Section 1A** (FRS 102 entry point, Section 1A election tagged).
- Growing company likely to breach micro next year: consider FRS 102 Section 1A now for continuity — a mid-life change of standard is tolerated but triggers restated comparatives, which adds dimension axes on every tagged prior-year fact.

## Example `schemaRef` block for FRS 102 + CT comp

```xml
<ix:references>
  <link:schemaRef
      xlink:type="simple"
      xlink:href="https://xbrl.frc.org.uk/FRS-102/2023-01-01/FRS-102-2023-01-01.xsd"/>
  <link:schemaRef
      xlink:type="simple"
      xlink:href="http://www.hmrc.gov.uk/schemas/ct/comp-detail/2023-01-01"/>
</ix:references>
```

One `<ix:references>` block holds as many `<link:schemaRef>` as the document needs. Put it inside `<ix:header>` which itself lives inside `<body>` (or at the very top of `<body>`, conventionally wrapped in a hidden `<div style="display:none">`).

## Picking badly — consequences

- **Over-taxonomy** (e.g. FRS 102 full on a micro). Schema validation passes but presentation is wrong (e.g. deferred-tax disclosures that aren't legally presentable at micro level). Companies House may reject on content rules; HMRC will usually pass.
- **Under-taxonomy** (e.g. FRS 105 on a company that's outgrown micro). Validation passes but the accounts are not compliant with CA 2006. Companies House won't catch it on ingest but a later review, audit, or HMRC enquiry will.
- **Wrong version year.** Using the 2022 entry point for a period starting in 2023 may work if no concepts moved, but any concept added/moved in 2023 will surface as an unresolved QName. Always match entry-point year to period-start year.

## Migration between taxonomies

If the entity moves from FRS 105 to FRS 102 Section 1A (typical growth path):

- This year's accounts use the FRS 102 entry point.
- Comparatives must be restated to FRS 102 format — tag prior-year figures with FRS 102 concepts, not FRS 105 concepts.
- Tag the `AccountingStandardsApplied` concept and, optionally, a `ChangeInAccountingStandardsApplied` narrative explaining the transition.
- Audit firms often require a transition note even when not strictly required by Section 1A.

Do not file one year's comparatives tagged under the old taxonomy and the current year under the new — it will not validate as a single document because the concepts differ in QName.
