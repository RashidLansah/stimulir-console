# Minimum Tagging List (MTL)

HMRC's **Minimum Tagging List** is the floor: the set of concepts that *must* be tagged on any iXBRL document accompanying a CT600. Tagging more than MTL is allowed and sometimes required for Companies House full accounts; tagging less fails HMRC validation.

The MTL is narrower than Full Tagging but wider than "just the headline numbers". For small companies the practical MTL is roughly 60-100 concepts covering entity info, primary statements, key notes, and CT comp reconciliation.

## Which documents the MTL applies to

- **Accounts attached to CT600** — MTL is the bar.
- **CT computation attached to CT600** — separate MTL for the comp taxonomy; see `ct-comp-tags.md`.
- **Accounts filed to Companies House** — Companies House's expected tag set partly overlaps MTL but adds detailed-P&L and directors'-report tags in many cases. Check the filing route.

For micro-entities (FRS 105) the legal minimum disclosures are small enough that the MTL and the whole accounts basically coincide.

## MTL categories

The MTL is organised into sections. Below is the coverage a small-company tagger needs; the official list is published by HMRC and updated annually.

### A. Entity identification (always required)

- `uk-bus:EntityCurrentLegalOrRegisteredName`
- `uk-bus:UKCompaniesHouseRegisteredNumber`
- `uk-bus:StartDateForPeriodCoveredByReport`
- `uk-bus:EndDateForPeriodCoveredByReport`
- `uk-bus:BalanceSheetDate`
- `uk-bus:EntityAccountsTypeFullOrAbbreviated`
- `uk-bus:AccountingStandardsApplied`
- `uk-bus:DescriptionPrincipalActivities` (narrative)
- `uk-bus:EntityDormantTruefalse`

### B. Directors and officers

- `uk-bus:NameEntityOfficer` — one per director, dimensioned by `EntityOfficersDimension`.
- `uk-bus:OfficerRoleDescription` or role-specific concept (`Director`, `Secretary`).
- For director appointment / resignation dates within the period: `uk-bus:DateOfficerAppointed` / `uk-bus:DateOfficerResigned`.

### C. Primary P&L lines

- `uk-gaap:TurnoverRevenue`
- `uk-gaap:CostSales`
- `uk-gaap:GrossProfitLoss`
- `uk-gaap:AdministrativeExpenses`
- `uk-gaap:OperatingProfitLoss`
- `uk-gaap:ProfitLossBeforeTax`
- `uk-gaap:TaxTaxCreditOnProfitOrLossOnOrdinaryActivities`
- `uk-gaap:ProfitLoss`

### D. Primary balance-sheet lines

- `uk-gaap:PropertyPlantEquipment`
- `uk-gaap:IntangibleAssets`
- `uk-gaap:Investments`
- `uk-gaap:TotalInventories`
- `uk-gaap:TradeDebtorsTradeReceivables`
- `uk-gaap:OtherDebtorsCurrent`
- `uk-gaap:CashBankOnHand`
- `uk-gaap:TotalCurrentAssets`
- `uk-gaap:TradeCreditorsTradePayables`
- `uk-gaap:CreditorsDueWithinOneYear`
- `uk-gaap:CreditorsDueAfterOneYear`
- `uk-gaap:NetAssetsLiabilities`
- `uk-gaap:CalledUpShareCapital` (dimensioned by share class)
- `uk-gaap:SharePremiumAccount`
- `uk-gaap:RetainedEarningsAccumulatedLosses`
- `uk-gaap:Equity`

### E. Cash flow (FRS 102 full — not required for FRS 105 or Section 1A where cash flow is optional)

- `uk-gaap:NetCashFlowsFromUsedInOperatingActivities`
- `uk-gaap:NetCashFlowsFromUsedInInvestingActivities`
- `uk-gaap:NetCashFlowsFromUsedInFinancingActivities`
- `uk-gaap:NetIncreaseDecreaseInCashCashEquivalents`

### F. Key notes (always required for small/medium)

- Accounting policies narrative — `uk-gaap:DescriptionAccountingPolicyMeasurementBases` plus policy-specific children.
- Average number of employees — `uk-bus:AverageNumberEmployeesDuringPeriod`.
- Directors' remuneration total — `uk-gaap:DirectorsRemuneration` (small companies may be exempt from individual breakdown but aggregate tag is standard).
- Dividends paid — `uk-gaap:DividendsPaid`.
- Related-party transactions — narrative under `uk-gaap:DescriptionRelatedPartyTransactions` if any.

## Example — minimum entity block

```xml
<ix:nonNumeric contextRef="period-current"
               name="uk-bus:EntityCurrentLegalOrRegisteredName">
  <ENTITY_NAME>
</ix:nonNumeric>
<ix:nonNumeric contextRef="period-current"
               name="uk-bus:UKCompaniesHouseRegisteredNumber">
  <COMPANY_NUMBER>
</ix:nonNumeric>
<ix:nonNumeric contextRef="period-current"
               name="uk-bus:StartDateForPeriodCoveredByReport"
               format="ixt:date-day-monthname-year-en">
  <PERIOD_START>
</ix:nonNumeric>
<ix:nonNumeric contextRef="period-current"
               name="uk-bus:EndDateForPeriodCoveredByReport"
               format="ixt:date-day-monthname-year-en">
  <PERIOD_END>
</ix:nonNumeric>
```

## Example — directors' remuneration aggregate (Section 1A small)

```xml
<ix:nonFraction contextRef="period-current"
                name="uk-gaap:DirectorsRemuneration"
                unitRef="GBP"
                decimals="0">
  <AMOUNT>
</ix:nonFraction>
```

If the entity is FRS 102 full (medium/large), individual directors' emoluments are tagged via the `EntityOfficersDimension` typed axis — see `core-tagging-patterns.md` → "Directors' remuneration".

## What MTL does NOT require (but Full Tagging does)

- Detailed profit and loss (line-by-line expense breakdown) — `uk-dpl:*` tags.
- Note-by-note tangible/intangible asset movement schedules (cost, additions, disposals, depreciation charge, closing NBV) — FRS 102 requires the narrative, MTL only asks for closing NBV.
- Debtors / creditors ageing splits beyond the primary `WithinOneYear` / `AfterOneYear` cut.
- Directors' advances / credits granted and repaid (Full Tagging uses `AdvancesCreditsDirectors*` tags dimensioned by officer).
- Share capital note — allotments, classes detail, rights attaching.
- Pension cost breakdown.

Companies House's full-accounts route tends to expect Full Tagging for items actually presented in the accounts. If your accounts show a fixed-asset note, Companies House expects the movement schedule tags even though HMRC's MTL is silent. Pragmatic rule: tag everything that appears as a distinct line in the accounts.

## How to audit MTL coverage

Arelle post-validation has an "infoset" view listing every tagged fact. Against the official MTL spreadsheet (published by HMRC), compare:

1. Every concept in MTL that applies to the entity (e.g. skip pensions if no pension scheme).
2. Every concept actually tagged in your document.
3. The diff is your gap.

For a programmatic pipeline, maintain the MTL as a JSON/YAML list and diff against the output before shipping. The absence of a tag is silent — HMRC rejects on submission, so catching it locally saves a failed filing round-trip.

## Small-company exemptions affecting MTL

- **Section 1A small** — directors' remuneration individual breakdown not required; related-party with controlling party narrative is required only if material.
- **Audit exempt** — no auditor's report, no auditor's report tags. The accounts themselves still need the full MTL.
- **Dormant** — simplified balance sheet; tag `EntityDormantTruefalse` as `true` and most P&L tags become nil. Still tag them (with value 0 or omit, per the nil convention chosen).
- **Abridged accounts** — allowed under Section 1A; members must agree; tagging is still required for whatever is presented. Abridged P&L starts at gross profit, not turnover; tag accordingly.

## Annual MTL updates

HMRC publishes MTL revisions aligned with new FRC taxonomy releases. The 2023 suite is the current reference here. When the 2024 (or later) suite publishes:

1. Diff the concept list — usually a handful of additions, rare removals.
2. Update entry-point URIs everywhere.
3. Re-run validation on baseline known-good files against the new taxonomy — concepts sometimes get renamed (URI changes) even when semantically identical.
4. Update this reference file with the new schema year.

Until that update happens, files tagged against the 2023 suite remain valid for periods starting in the 2023 taxonomy year.
