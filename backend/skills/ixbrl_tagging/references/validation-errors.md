# Validation errors and how to fix them

Ranked by how often they appear in real rejections. For every error, the pattern is: **read the validator log carefully**, find the offending `contextRef` or `name`, fix at source, re-run.

## 1. Period context mismatch

**Symptom:** Validator reports "context period does not match reporting period" or the CT600 service rejects the attached computation with "period declared on CT600 does not match period on attachments".

**Causes:**
- Start or end date off by one day (leap-year error — 366-day period rendered as 365).
- Copy-pasted context from a prior year's file, end date never updated.
- Multiple contexts for what should be the same period, drifting by a day.
- CTAP split not applied — one 15-month accounts period attached to a 12-month CT600.

**Fix:** Define exactly one period context per distinct period. Reuse its `id` across every fact that belongs to that period. Calendar-check dates against the CT600 period and the Companies House accounting reference date (ARD).

Example of a correctly declared context:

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

## 2. Fact-dimension mismatch

**Symptom:** "Fact X violates dimensional validation" or "Missing required dimension member" or "Invalid dimension for primary item".

**Cause:** The concept is dimensionally qualified in the taxonomy (share capital by share class, directors' remuneration by officer, prior-year restatement axis) but the context attached to the fact lacks the required `<xbrldi:explicitMember>` or `<xbrldi:typedMember>` segment. Or the segment is there but references a member that isn't valid for that concept.

**Fix:** Look up the concept in the taxonomy (Arelle → View → Concepts tree, or FRC's online viewer) to find which hypercubes it participates in. Add the required segment to the context. For share capital, that's almost always `uk-bus:ClassesShareCapitalDimension` with a value like `uk-bus:OrdinaryShareClass1`.

Example — context with share class dimension:

```xml
<xbrli:context id="instant-current-ordinary">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk/">
      <COMPANY_NUMBER>
    </xbrli:identifier>
    <xbrli:segment>
      <xbrldi:explicitMember dimension="uk-bus:ClassesShareCapitalDimension">
        uk-bus:OrdinaryShareClass1
      </xbrldi:explicitMember>
    </xbrli:segment>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:instant><PERIOD_END></xbrli:instant>
  </xbrli:period>
</xbrli:context>
```

## 3. Sign inconsistency / sign-flip

**Symptom:** HMRC's validator: "Fact value inconsistent with concept balance type", or a calc linkbase check fails with "sum does not reconcile".

**Cause:** Storing a negative number for a fact whose concept has credit balance (e.g. turnover of `-100000`) because the accounts display it neutrally. Or using the `sign="-"` attribute to store a negative when the presentation already shows brackets and the underlying balance is positive.

**Rule:**
- Store the fact at its **inherent accounting value**. A turnover of £100k is `100000`, not `-100000`, regardless of how it's displayed.
- The `sign="-"` attribute on `<ix:nonFraction>` controls **display only** — it does not change the stored value.
- Losses on credit-balanced concepts (e.g. `uk-gaap:ProfitLoss` for a loss) *are* stored negative — that's genuine.

Example — positive admin expenses displayed in brackets:

```xml
<ix:nonFraction contextRef="period-current"
                name="uk-gaap:AdministrativeExpenses"
                unitRef="GBP"
                decimals="0"
                sign="-">
  <AMOUNT>
</ix:nonFraction>
```

The displayed text becomes `(<AMOUNT>)`; the stored fact is the positive `<AMOUNT>`.

## 4. Missing mandatory fact

**Symptom:** "Mandatory concept X not reported" or Companies House ingestion rejects with "Incomplete tagging".

**Cause:** FRC and HMRC have lists of concepts that must appear at least once in any valid submission:
- Entity name, Companies House number, accounting period start/end, currency.
- Balance-sheet totals (total assets, total equity).
- Profit/loss for the year.
- For CT: profit-per-accounts, total profits chargeable, CT payable.

**Fix:** Keep a checklist of mandatory concepts for the taxonomy in use. Arelle's "Infoset" view after validation flags missing mandatories. The MTL in `minimum-tagging-list.md` enumerates the baseline for small-company filings.

## 5. Undefined unit or context

**Symptom:** "unitRef 'X' not resolved" or "contextRef 'Y' not found".

**Cause:** A fact references a `unitRef` or `contextRef` ID that was never declared in the header, usually from a typo.

**Fix:** Check every `unitRef="..."` resolves to a `<xbrli:unit id="...">` declaration and every `contextRef="..."` resolves to a `<xbrli:context id="...">` declaration. Validators list them but the failure line only names the first offender.

## 6. Schema not resolvable

**Symptom:** "Cannot resolve schema at URL ..." or a cascade of "Unknown QName" errors for every FRC concept.

**Cause:** Offline validator can't reach `xbrl.frc.org.uk`, or the taxonomy-package mapping is missing, or the URI in `<link:schemaRef>` is wrong.

**Fix:** Download the FRC taxonomy package (see `tooling.md`), load it into Arelle via `--package`, and the offline resolver takes over. Verify the URL in `<link:schemaRef>` matches exactly — a trailing slash, case mismatch, or wrong year breaks resolution.

## 7. Decimals / precision conflict

**Symptom:** "Decimals attribute value X inconsistent with reported value".

**Cause:** A fact like `decimals="0"` with a value reported to the penny (e.g. `12345.67`). The validator treats the value as rounded to the declared decimals and the unrounded penny tail is a contradiction.

**Fix:** Either round the value to match `decimals`, or widen `decimals` to cover the precision actually present. `decimals="-3"` means "rounded to thousands" — use for accounts presented in £'000.

## 8. Duplicate facts

**Symptom:** "Duplicate fact reported with different value" or "Same fact reported twice".

**Cause:** The same concept with the same context and unit appears twice with different values — common when both a summary and a detail section mention the same figure and both get tagged independently.

**Fix:** Pick one location as the canonical tag. The detail (DPL) usually wins; summary P&L turnover uses the same concept and context but can be untagged or marked with `continuation`/`tuple` structure. Easiest: delete the duplicate.

## 9. Calc linkbase / arithmetic failure

**Symptom:** Warning (not always a hard error) like "Gross profit does not equal turnover minus cost of sales".

**Cause:** The taxonomy's calculation linkbase asserts relationships — turnover − cost of sales = gross profit, current assets − current liabilities = net current assets. If tagged values don't reconcile (often due to rounding differences when accounts are in £'000), calc validation warns.

**Fix:** Reconcile at the stored-value level, not the displayed-value level. If the accounts legitimately show a rounding difference, most validators tolerate a one-unit mismatch; larger drifts mean a tag is wrong.

## 10. Inline XBRL transformation error

**Symptom:** "Transformation does not match format" on dates, numbers, or percentages.

**Cause:** `<ix:nonFraction>` or `<ix:nonNumeric>` has a `format` attribute but the inner text doesn't match. Example: `format="ixt:datedaymonthyear"` on text that reads `2024-01-01` — the transform expects `01 January 2024`.

**Fix:** Use the matching transform. For ISO dates (`2024-01-01`) use `format="ixt:date-monthname-day-year-en"` only if text actually reads "January 01 2024"; for ISO text, omit `format` altogether — the validator accepts raw ISO in a date-typed concept without a transform.

Common transforms (prefix `ixt:` = `http://www.xbrl.org/inlineXBRL/transformation/2020-02-12`):

| Source text | Transform |
|-------------|-----------|
| `1 January 2024` | `ixt:date-day-monthname-year-en` |
| `January 2024` | `ixt:date-monthname-year-en` |
| `(1,234)` | `ixt:numdotdecimal` with `sign="-"` |
| `1,234.56` | `ixt:numdotdecimal` |

## 11. XHTML well-formedness

**Symptom:** "Document is not well-formed XML" — validator refuses to start.

**Cause:** The file parses as HTML but not as XHTML — unclosed `<br>`, attributes without quotes, `<p>` nested inside `<p>`, ampersand not escaped.

**Fix:** Serve as XHTML Strict. Every tag self-closing (`<br/>`, `<img ... />`), every attribute quoted, every `&` as `&amp;`. Arelle refuses to start validation if the XML parser fails first.

## 12. Namespace prefix undefined

**Symptom:** "Prefix 'uk-core' is not bound".

**Cause:** The root `<html>` doesn't declare the namespace, or a typo on a rarely-used prefix.

**Fix:** Declare every prefix used anywhere in the document on the root element. The FRC 2023 core prefix is `http://xbrl.frc.org.uk/cd/2023-01-01/core` — earlier years use different dates in the URI.

## Debugging flow

When the file is rejected, in order:

1. Read the validator's **first error**. Many later errors cascade from one root cause.
2. Locate the offending `contextRef` / `name` / `unitRef` in the source.
3. Compare against a known-good example (this reference, or a prior accepted filing).
4. Fix, re-run validator, repeat.

Do not mass-edit in response to a long log. Fix the first error, re-validate, and the log usually shortens sharply.
