# Core tagging patterns

The 40-60 tags below cover roughly 80% of a typical small-company full accounts set. QNames use the `uk-gaap` / `uk-bus` / `uk-core` prefixes from the FRC 2023 suite — declare prefixes on the root `<html>`.

All examples use placeholders (`<AMOUNT>`, `<PERIOD_START>`, `<PERIOD_END>`). Never paste live figures into this reference.

## Namespace declarations (root element)

```xml
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
      xmlns:link="http://www.xbrl.org/2003/linkbase"
      xmlns:xlink="http://www.w3.org/1999/xlink"
      xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
      xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
      xmlns:uk-core="http://xbrl.frc.org.uk/cd/2023-01-01/core"
      xmlns:uk-bus="http://xbrl.frc.org.uk/cd/2023-01-01/business"
      xmlns:uk-gaap="http://xbrl.frc.org.uk/fr/2023-01-01/core"
      xmlns:uk-direp="http://xbrl.frc.org.uk/reports/2023-01-01/direp">
```

Prefix exact URIs change by taxonomy year — always pull them from the active entry-point schema, don't copy from another year's document.

## Entity information (tagged once per document)

| Concept | QName | Context | Type |
|---------|-------|---------|------|
| Entity registered number | `uk-bus:UKCompaniesHouseRegisteredNumber` | Period | Text |
| Entity name | `uk-bus:EntityCurrentLegalOrRegisteredName` | Period | Text |
| Entity trading status | `uk-bus:EntityDormantTruefalse` | Period | Boolean |
| Accounting standards applied | `uk-bus:AccountingStandardsApplied` | Period | Enumeration |
| Entity accounts type | `uk-bus:EntityAccountsTypeFullOrAbbreviated` | Period | Enumeration |
| Period start / end | `uk-bus:StartDateForPeriodCoveredByReport` / `uk-bus:EndDateForPeriodCoveredByReport` | Period | Date |

Example:

```xml
<ix:nonNumeric contextRef="period"
               name="uk-bus:EntityCurrentLegalOrRegisteredName">
  <AMOUNT_OR_ENTITY_NAME>
</ix:nonNumeric>
<ix:nonNumeric contextRef="period"
               name="uk-bus:UKCompaniesHouseRegisteredNumber">
  <COMPANY_NUMBER>
</ix:nonNumeric>
```

## Profit & loss — top lines

| Concept | QName | Balance | Notes |
|---------|-------|---------|-------|
| Turnover | `uk-gaap:TurnoverRevenue` | credit | Enter positive |
| Cost of sales | `uk-gaap:CostSales` | debit | Enter positive |
| Gross profit / (loss) | `uk-gaap:GrossProfitLoss` | credit | Loss = negative |
| Administrative expenses | `uk-gaap:AdministrativeExpenses` | debit | Enter positive |
| Other operating income | `uk-gaap:OtherOperatingIncomeFormat1` | credit | |
| Operating profit / (loss) | `uk-gaap:OperatingProfitLoss` | credit | |
| Interest receivable | `uk-gaap:InterestReceivableSimilarIncome` | credit | |
| Interest payable | `uk-gaap:InterestPayableSimilarCharges` | debit | |
| Tax on profit | `uk-gaap:TaxTaxCreditOnProfitOrLossOnOrdinaryActivities` | debit | |
| Profit / (loss) for financial year | `uk-gaap:ProfitLoss` | credit | |

Example — turnover, and admin expenses displayed in brackets (stored positive, `sign="-"` flips display only):

```xml
<ix:nonFraction contextRef="period-current" name="uk-gaap:TurnoverRevenue"
                unitRef="GBP" decimals="0"><AMOUNT></ix:nonFraction>

<ix:nonFraction contextRef="period-current" name="uk-gaap:AdministrativeExpenses"
                unitRef="GBP" decimals="0" sign="-"><AMOUNT></ix:nonFraction>
```

## Balance sheet — fixed assets

| Concept | QName | Balance | Context |
|---------|-------|---------|---------|
| Property plant and equipment | `uk-gaap:PropertyPlantEquipment` | debit | Instant |
| Intangible assets | `uk-gaap:IntangibleAssets` | debit | Instant |
| Investments (fixed) | `uk-gaap:Investments` | debit | Instant |
| Accumulated depreciation, PPE | `uk-gaap:AccumulatedDepreciationImpairmentPropertyPlantEquipment` | credit | Instant |

Example — net book value of PPE at year end:

```xml
<ix:nonFraction contextRef="instant-current" name="uk-gaap:PropertyPlantEquipment"
                unitRef="GBP" decimals="0"><AMOUNT></ix:nonFraction>
```

## Balance sheet — current assets

| Concept | QName | Balance |
|---------|-------|---------|
| Trade debtors | `uk-gaap:TradeDebtorsTradeReceivables` | debit |
| Other debtors | `uk-gaap:OtherDebtorsCurrent` | debit |
| Cash at bank | `uk-gaap:CashBankOnHand` | debit |
| Stocks / inventories | `uk-gaap:TotalInventories` | debit |

## Balance sheet — creditors

| Concept | QName | Balance |
|---------|-------|---------|
| Trade creditors | `uk-gaap:TradeCreditorsTradePayables` | credit |
| Corporation tax creditor | `uk-gaap:CurrentTaxForPeriod` (P&L) / `uk-gaap:TaxationSocialSecurityPayable` (BS) | credit |
| Accruals | `uk-gaap:AccruedLiabilitiesDeferredIncome` | credit |
| Directors' loans (CR) | `uk-gaap:AmountsOwedToDirectors` | credit |

## Equity

| Concept | QName | Balance |
|---------|-------|---------|
| Called-up share capital | `uk-gaap:Equity` (parent) / `uk-gaap:CalledUpShareCapital` | credit |
| Share premium | `uk-gaap:SharePremiumAccount` | credit |
| Retained earnings | `uk-gaap:RetainedEarningsAccumulatedLosses` | credit |
| Total equity | `uk-gaap:Equity` | credit |

Example — called-up share capital with class dimension (ordinary shares):

```xml
<ix:nonFraction contextRef="instant-current-ordinary" name="uk-gaap:CalledUpShareCapital"
                unitRef="GBP" decimals="0"><AMOUNT></ix:nonFraction>
```

The context `instant-current-ordinary` carries a `<xbrldi:explicitMember dimension="uk-bus:ClassesShareCapitalDimension">uk-bus:OrdinaryShareClass1</xbrldi:explicitMember>` segment. If you have only one share class the dimension is still required — that's where most "fact-dimension mismatch" errors come from on share capital.

## Directors' remuneration

Full Tagging territory. Tag each director individually via the `DirectorNameDimension` typed axis.

```xml
<xbrli:context id="period-current-director-A">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk/">
      <COMPANY_NUMBER>
    </xbrli:identifier>
    <xbrli:segment>
      <xbrldi:typedMember dimension="uk-bus:EntityOfficersDimension">
        <uk-bus:EntityOfficersTypedMember>Director_A</uk-bus:EntityOfficersTypedMember>
      </xbrldi:typedMember>
    </xbrli:segment>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate><PERIOD_START></xbrli:startDate>
    <xbrli:endDate><PERIOD_END></xbrli:endDate>
  </xbrli:period>
</xbrli:context>
```

## Dividends

```xml
<ix:nonFraction contextRef="period-current" name="uk-gaap:DividendsPaid"
                unitRef="GBP" decimals="0"><AMOUNT></ix:nonFraction>
```

Dividends paid is debit-balance — enter cash paid out as a positive number. Common mistake: entering it negative because the P&L appropriation shows brackets.

## Detailed profit and loss (DPL)

Separate schema import (`dpl-2023-01-01.xsd`). DPL tags break down admin expenses line by line — rent, telephone, bank charges, motor, professional fees, etc. Use only when presenting a detailed P&L; micros should not.

## Unit declarations

Every `unitRef` must resolve to a `<xbrli:unit id="...">` in the header:

```xml
<xbrli:unit id="GBP"><xbrli:measure>iso4217:GBP</xbrli:measure></xbrli:unit>
<xbrli:unit id="shares"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit>
<xbrli:unit id="pure"><xbrli:measure>xbrli:pure</xbrli:measure></xbrli:unit>
```

## Decimals attribute

- Whole pounds: `decimals="0"`.
- Thousands presentation (`£'000`): `decimals="-3"` — stored fact is still whole pounds.
- Percentages: `decimals="2"` or `"4"`.
- Share counts: `decimals="INF"`.

Never use `precision=` — always `decimals=`.
