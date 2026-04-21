# CT computation tags

Tags specific to the tagged computations that accompany a CT600. Lives in the HMRC CT detail taxonomy (`ct-comp-detail`), imported alongside the FRC accounts taxonomy.

A typical CT submission to HMRC contains three iXBRL-tagged documents (often packaged into one XHTML file with multiple `<link:schemaRef>`):

1. The accounts (FRC taxonomy).
2. The tax computation (HMRC CT comp taxonomy).
3. The CT600 return itself (HMRC CT taxonomy — usually produced by the submission skill, not this one).

This reference focuses on (2).

## Schema imports (dual-taxonomy document)

```xml
<ix:references>
  <link:schemaRef xlink:type="simple"
      xlink:href="https://xbrl.frc.org.uk/FRS-102/2023-01-01/FRS-102-2023-01-01.xsd"/>
  <link:schemaRef xlink:type="simple"
      xlink:href="http://www.hmrc.gov.uk/schemas/ct/comp-detail/2023-01-01"/>
</ix:references>
```

Namespace prefixes for the HMRC CT comp:

```xml
xmlns:ct-comp="http://www.hmrc.gov.uk/schemas/ct/comp-detail/2023-01-01"
```

## Core computation tags

| Concept | QName | Balance | Context |
|---------|-------|---------|---------|
| Profit per accounts | `ct-comp:ProfitLossOnOrdinaryActivitiesBeforeTax` | credit | Period |
| Add-back: depreciation | `ct-comp:DepreciationAddBack` | debit | Period |
| Add-back: amortisation | `ct-comp:AmortisationAddBack` | debit | Period |
| Add-back: client entertainment | `ct-comp:EntertainmentDisallowable` | debit | Period |
| Deduct: capital allowances | `ct-comp:CapitalAllowances` | credit | Period |
| Trading profit adjusted | `ct-comp:TradingProfitAdjusted` | credit | Period |
| Non-trading loan relationships | `ct-comp:NonTradingLoanRelationshipsCreditDebit` | varies | Period |
| Chargeable gains | `ct-comp:ChargeableGainsLosses` | credit | Period |
| Trading losses brought forward | `ct-comp:TradingLossesBroughtForwardUsed` | credit | Period |
| Total profits chargeable | `ct-comp:TotalProfitsChargeableCorporationTax` | credit | Period |
| Corporation tax at main rate | `ct-comp:CorporationTaxOnProfits` | debit | Period |
| Marginal relief | `ct-comp:MarginalRelief` | credit | Period |
| Corporation tax liability | `ct-comp:CorporationTaxPayable` | debit | Period |

## Example — capital allowances claimed

```xml
<ix:nonFraction contextRef="period-current"
                name="ct-comp:CapitalAllowances"
                unitRef="GBP"
                decimals="0">
  <AMOUNT>
</ix:nonFraction>
```

Capital allowances is a **deduction** from trading profit. The concept is credit-balanced so enter the claim as a positive number; the computation's arithmetic subtracts it downstream.

## Example — trading losses brought forward, with partial use

When losses are partly used and partly carried forward, two tags are needed:

```xml
<!-- losses used this year to reduce taxable profit -->
<ix:nonFraction contextRef="period-current"
                name="ct-comp:TradingLossesBroughtForwardUsed"
                unitRef="GBP"
                decimals="0">
  <AMOUNT>
</ix:nonFraction>

<!-- losses still carried forward at year end -->
<ix:nonFraction contextRef="instant-current"
                name="ct-comp:TradingLossesCarriedForward"
                unitRef="GBP"
                decimals="0">
  <AMOUNT>
</ix:nonFraction>
```

The first uses a *period* context (usage during the year). The second uses an *instant* context (stock at year end). HMRC cross-checks brought-forward + arising – used = carried-forward and fails the submission if the arithmetic doesn't reconcile.

## Marginal relief (small profits / main rate boundary)

For periods from 1 April 2023, the main rate is 25% with small profits rate 19% and marginal relief between £50k and £250k of augmented profits (divided by number of associated companies + 1 and pro-rated for short periods).

```xml
<ix:nonFraction contextRef="period-current"
                name="ct-comp:MarginalRelief"
                unitRef="GBP"
                decimals="2">
  <AMOUNT>
</ix:nonFraction>
```

If associated companies > 0, also tag:

```xml
<ix:nonFraction contextRef="period-current"
                name="ct-comp:NumberAssociatedCompanies"
                unitRef="pure"
                decimals="INF">
  <COUNT>
</ix:nonFraction>
```

## Example — R&D relief (RDEC or SME scheme)

Separate set of tags. For SME additional deduction:

```xml
<ix:nonFraction contextRef="period-current"
                name="ct-comp:ResearchDevelopmentAdditionalDeduction"
                unitRef="GBP"
                decimals="0">
  <AMOUNT>
</ix:nonFraction>
```

For payable R&D tax credit (loss-making SME surrendering losses for cash):

```xml
<ix:nonFraction contextRef="period-current"
                name="ct-comp:ResearchDevelopmentTaxCreditClaimed"
                unitRef="GBP"
                decimals="2">
  <AMOUNT>
</ix:nonFraction>
```

RDEC has its own concept set (`ResearchDevelopmentExpenditureCredit*`). Rates and mechanics changed for periods on/after 1 April 2024 (merged scheme) — tag against the taxonomy year matching the period start.

## Directors' loan / s455

If there's a director's loan outstanding nine months after period end that attracts s455 tax:

```xml
<ix:nonFraction contextRef="period-current"
                name="ct-comp:Section455TaxPayable"
                unitRef="GBP"
                decimals="2">
  <AMOUNT>
</ix:nonFraction>
<ix:nonFraction contextRef="instant-current"
                name="ct-comp:LoansToParticipatorsOutstanding"
                unitRef="GBP"
                decimals="0">
  <AMOUNT>
</ix:nonFraction>
```

Rate for s455 is aligned with dividend upper rate (33.75% for periods from 6 April 2022).

## Minimum computation coverage (what HMRC insists on)

At a minimum, the computation must tag:

- Profit/loss per accounts (the top line of the comp).
- Each adjustment (depreciation add-back, non-allowable items, capital allowances).
- Trading profit adjusted for tax.
- Any loss relief (brought forward, current year, group, carry back).
- Total profits chargeable.
- CT liability by rate (main rate, small profits rate).
- Marginal relief if applicable.
- Final CT payable.

Missing any of these is the main reason computations are rejected by HMRC's ingestion even when the accounts pass. See `validation-errors.md` → "Missing mandatory fact".

## Context reuse across accounts + computation

The same `contextRef` ID can be used by facts from both taxonomies *if* the period and entity are identical. In practice: define one `period-current` context at the top of the file and reference it from both FRC-tagged accounts figures and HMRC CT comp figures. This reduces header bulk and eliminates a class of "period mismatch" rejections where slightly different contexts for the same year disagree.

```xml
<xbrli:context id="period-current">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk/">
      <COMPANY_NUMBER>
    </xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate><PERIOD_START></xbrli:startDate>
    <xbrli:endDate><PERIOD_END></xbrli:endDate>
  </xbrli:period>
</xbrli:context>
```

One context, reused by `uk-gaap:TurnoverRevenue`, `uk-gaap:ProfitLoss`, and `ct-comp:ProfitLossOnOrdinaryActivitiesBeforeTax` — valid and preferred.

## Accounting period vs CTAP

The accounting period and the Corporation Tax Accounting Period (CTAP) are *not always the same*. A first-period 15-month incorporation straddle must be split into two CTAPs (12 months + balance). Each CTAP needs its own tagged computation. The accounts are still one document covering the full 15 months.

When this happens:
- One accounts file, one period context for the full 15 months.
- Two computation files (or two sets of computation tags in one file with two period contexts).
- Two CT600 submissions.

Flag this early — the user may not know.
