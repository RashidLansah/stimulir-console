# FinanceOps — HMRC Filing Skills Plan

## Classification decision

HMRC filings (VAT, PAYE, Corporation Tax, Self Assessment, CIS) belong to **FinanceOps**, not LegalOps.

Rule applied: **the domain that owns the source data owns the filing.** HMRC filings are derived from the financial ledger — no ledger, no return. Corpsec filings are derived from the legal entity's state (directors, shareholders, registered office). LegalOps therefore stays scoped to Companies House only (see `LEGAL_OPS_WORKSPACE_NOTES.md`).

Reinforcing signals: professional body alignment (ACCA/CIMA/ICAEW for tax, not ICSA/CGI), workflow integration (VAT recon is part of month-end close; RTI is part of payroll run; CT provision is part of year-end accounts), and Jenesys alignment (bookkeeping → tax filing is the natural data pipeline, same product family).

## Implementation style divergence from LegalOps

Unlike `companies-house-filing` which drives a browser via Claude in Chrome, HMRC filings are **API-first**. Making Tax Digital (MTD), Real Time Information (RTI), and increasingly CT and SA all have OAuth-authenticated JSON APIs with sandbox environments. Skills should primarily call APIs from `scripts/` modules, not automate a browser.

Stimulir should eventually pursue **HMRC software-vendor recognition** (3-6 month compliance process) to file directly on customers' behalf rather than routing through Xero/QuickBooks. This unlocks native submission as a product primitive and parallels the £200-£1000/year/seat that recognised software (TaxCalc, Xero Tax, IRIS, Digita) charges today.

## Skill inventory

### Filing skills (direct submissions)

| Skill | Scope | Cadence | API |
|-------|-------|---------|-----|
| `vat-mtd-filing` | Quarterly VAT returns via MTD; 9-box summary; flat-rate / cash / annual scheme variants | Quarterly | MTD VAT |
| `vat-registration` | VAT1, VAT7, VAT484, VAT68; threshold monitoring at £90k | Ad hoc | HMRC forms service |
| `paye-rti-submission` | FPS on/before pay date; EPS by 19th monthly | Monthly | RTI |
| `paye-lifecycle` | Starter checklist, P45, benefits onboarding, tax code changes | Per-employee event | RTI |
| `paye-year-end` | Final FPS, P60, P11D, P11D(b), Class 1A NI | Annual (Apr-Jul) | RTI + P11D service |
| `corporation-tax-return` | CT600 with iXBRL accounts; main rate + small profits rate + marginal relief; R&D, capital allowances, loss relief | Annual (9mo+1d after YE) | CT online |
| `self-assessment` | SA100 for directors; SA800 partnership; SA109 non-resident | Annual (31 Jan) | SA online |
| `cis-monthly-return` | CIS300 + subcontractor verification | Monthly | CIS |

### Supporting skills (shared infrastructure)

| Skill | Purpose |
|-------|---------|
| `hmrc-gateway-auth` | Government Gateway sign-in, OAuth for MTD / RTI / CT / SA scopes; normalises handoff across endpoints |
| `hmrc-tax-calendar` | Unified deadline tracker: VAT quarterly (stagger-aware), PAYE monthly, CT annual, SA annual, P11D annual |
| `ixbrl-tagging` | Tag accounts against FRC 2023 taxonomy for CT600 + Companies House full-accounts |
| `hmrc-status-reconciliation` | Poll HMRC post-submission; match against internal ledger; flag rounding discrepancies |

### Prep / logic skills (done before filing)

| Skill | Purpose |
|-------|---------|
| `vat-reconciliation` | Reconcile VAT control accounts against 9-box before submission; catches non-deductible input VAT, out-of-scope output VAT, reverse-charge |
| `r-and-d-claim` | SME scheme or RDEC merged scheme (post-Apr 2024); AIF form mandatory from Aug 2023; technical narrative + qualifying expenditure categorisation |
| `capital-allowances` | AIA (£1m), Full Expensing, SBA (3% SL), WDA on pools; asset classification per regime |
| `pension-auto-enrolment` | TPR Declaration of Compliance; re-enrolment every 3y; minimum 3%/5% contribution split; opt-out refund flows |

## Minimum viable bundle for SMB FinanceOps v1

Priority order covers ~70% of UK SMB market with one director + a few employees + VAT registered:

1. `hmrc-gateway-auth` (blocking — required for everything else)
2. `hmrc-tax-calendar` (blocking — needed for user trust that we won't miss deadlines)
3. `vat-mtd-filing` + `vat-reconciliation`
4. `paye-rti-submission` + `paye-lifecycle`
5. `corporation-tax-return` + `ixbrl-tagging`
6. `self-assessment` (director's personal return)
7. `pension-auto-enrolment`

Deferred to v2: CIS, R&D claim, P11D, PAYE year-end (April onwards of next tax year).

## Cross-workspace considerations

- **R&D tax credits, EMI option tax, SEIS/EIS applications** are Finance-primary but pull legal reference material from LegalOps. Keep the skills in FinanceOps; let them read from LegalOps via the knowledge graph.
- **Payroll / People boundary.** Current Stimulir taxonomy has no PeopleOps workspace. Payroll-as-tax-filing stays in FinanceOps. When Stimulir adds PeopleOps (likely trigger: 20+ employee customers), payroll-as-people-workflow migrates there while filings stay.
- **Jenesys as upstream.** Every HMRC filing skill reads from Jenesys-classified ledger data. FinanceOps skill design should assume Jenesys (or Xero/QuickBooks via connector) as the source of truth, not require manual data entry.

## Open architectural questions

1. **One skill per filing type vs one skill per API surface?** Currently proposed as per-filing (easier onboarding, clearer scope). Alternative: one `mtd` skill, one `rti` skill, one `ct` skill grouping by HMRC API boundary.
2. **Where does the HMRC software-vendor recognition application itself live?** Compliance/LegalOps (as corporate-level regulatory filing) or FinanceOps (as enablement for the product)? Probably LegalOps given it's a one-off regulatory submission, not a customer-facing feature.
3. **Sandbox vs production switching.** Every HMRC API has a sandbox. Skills need an env-aware submission path; probably a config flag at the skill or workspace level.
4. **Transactional atomicity.** RTI FPS + payroll journal in the ledger should be atomic — if FPS rejects, the journal shouldn't post. Needs a saga pattern, not a single skill.

## Reference: workspace taxonomy v0

```
FinanceOps (Jenesys-anchored)
├── Bookkeeping & ledger
├── Tax filings              ← this document's scope
├── Payroll operations
├── Cash & treasury
├── Management accounts
└── Shared infra: hmrc-gateway-auth, hmrc-tax-calendar, ixbrl-tagging

LegalOps (Stimulir-native)
└── Corporate secretarial    ← companies-house-filing skill only (v0)

EngineeringOps
└── (out of scope here)

GrowthOps
└── (out of scope here)
```

## Cross-references

- LegalOps scope decision and companies-house-filing skill details: `LEGAL_OPS_WORKSPACE_NOTES.md`
- Finance workspace data layer: `FINANCE_MEMORY_ARCHITECTURE.md`
- Stimulir accounting positioning: `Stimulir for Accounting - Working Backwards.md`
