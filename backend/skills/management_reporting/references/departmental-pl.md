# Departmental / function P&Ls

Break the total P&L down by function so each leader (VPE, CRO, COO / FD) sees their own numbers. Four stacks cover most companies: **COGS**, **S&M**, **R&D**, **G&A**. The stacks must tie back to the total P&L line-for-line — departmental P&Ls are a *re-cut* of the same ledger, not a parallel set of books.

## Function definitions

Pick one allocation boundary and apply consistently across the COA. Changing the boundary mid-year makes trends meaningless.

### COGS (Cost of goods sold / cost of revenue)

Costs that scale directly with serving customers. Typically:

- Hosting & infrastructure (production only, not dev / staging if material).
- Third-party APIs / data providers that customers consume.
- Payment processing fees (Stripe, GoCardless).
- Customer success and implementation salaries where those teams are directly billable or directly allocated to customers.
- Professional-services COGS (if the company sells services).

**Not in COGS**: engineering salaries (R&D), product design (R&D), sales (S&M), internal IT (G&A). Misallocation here distorts gross margin — check first if margin looks off.

### S&M (Sales & Marketing)

All GTM cost:

- Sales salaries, commissions, sales-ops.
- Marketing salaries.
- Marketing programmes: paid acquisition, content, events, sponsorships, swag.
- SDR / BDR teams.
- Marketing tools (HubSpot, Salesforce, ad platforms, attribution tools).
- Travel & entertainment for sales / marketing.

### R&D (Research & Development)

Product build:

- Engineering salaries (all levels).
- Product management salaries.
- Design salaries.
- Engineering tools: dev infrastructure not directly customer-facing, monitoring, CI, observability.
- Research spend (user research, experimentation tools).

If any R&D is capitalised, show gross R&D and the capitalised portion separately — investors look for both.

### G&A (General & Administrative)

Everything else required to run the company:

- Exec salaries (CEO, CFO, COO unless dedicated to a function).
- Finance, legal, HR salaries.
- Office rent, utilities, cleaning.
- Insurance (D&O, cyber, general).
- Professional fees: accounting, legal, audit.
- Internal IT / general software.
- Company-wide events, all-hands, offsites.

## Allocation of shared costs

Most costs post directly to one function. A minority are shared — rent, IT, insurance, exec salaries. Allocate consistently using one of three bases.

### Headcount-based (most common)

```
Function share = Function FTE / Total FTE
```

Use for: office rent, utilities, IT, insurance, general-purpose software, HR costs, internal events.

Example: office rent £20k / month, total 40 FTE. R&D has 20 FTE → R&D rent allocation = 50% × £20k = £10k.

### Revenue-based

```
Function share = Function revenue / Total revenue
```

Use for: costs that scale with revenue rather than people. Most G&A doesn't fit this base — be sparing.

### Usage-based

```
Function share = Function usage metric / Total usage metric
```

Use for: costs with a measurable driver. AWS with tagged resources (dev vs prod), software licences with seat counts, payment processing fees by function.

## Fully-loaded vs contribution view

Two useful views. Produce the fully-loaded view for the board, the contribution view for internal leader conversations.

### Fully-loaded

Every cost allocated to exactly one function. Sum of function P&Ls = total company P&L. This is the board view.

### Contribution margin

Each function sees only its directly-controllable costs. Shared / allocated G&A is shown separately below the function stack. Easier for leaders to act on, but the sum of function contribution margins exceeds company EBITDA (because shared costs are below the line).

Pick one, label clearly, and be consistent.

## Output structure

In the departmental-P&L tab (via the `xlsx` skill), one column per function with a Total column tying to the master P&L.

```
                     COGS    S&M    R&D    G&A    Total
Revenue              —       —      —      —      £X
Gross profit         (£X)    —      —      —      £X
  Gross margin %     —       —      —      —      X%

S&M programmes       —       £X     —      —      £X
S&M salaries         —       £X     —      —      £X
Total S&M            —       £X     —      —      £X

R&D salaries         —       —      £X     —      £X
R&D tools            —       —      £X     —      £X
Total R&D            —       —      £X     —      £X

G&A salaries         —       —      —      £X     £X
Office & occupancy   £X allocated across                £X
Total G&A            £X      £X     £X     £X     £X

EBITDA               —       —      —      —      £X
```

For the allocated rows, show the total on the right and the function splits on the left — so the allocation is visible. Hidden allocations lose trust.

## Function-level variance

Apply the same materiality rule as the master P&L (5% / £500) at the function level, plus a higher absolute threshold on the total function line (e.g. £2k) so small line-level variances within budget at function level don't over-report.

Function owners should see:

- Their function's total vs function budget.
- Each line within the function, flagged per materiality.
- Headcount vs function plan.
- Cost per output (cost per pipeline generated for S&M, cost per feature shipped for R&D — only if the company already tracks these meaningfully).

## Common pitfalls

| Mistake | Fix |
|---------|-----|
| COGS and R&D drifting (eng salaries leaking into COGS, CS salaries leaking into R&D) | Annual COA review; clear capitalisation policy; quarterly spot-check |
| Allocating customer-success to COGS when they're retention-focused | CS that drives renewal / expansion is S&M. CS that drives onboarding / implementation is COGS. Pick per team charter. |
| Changing allocation basis mid-year | Lock the basis at the start of the year. If it must change, restate prior periods. |
| No allocation at all (everything in G&A) | Gross margin and S&M efficiency become meaningless. Allocate. |
| Allocating marketing spend by product line without a real attribution method | Fine to leave unallocated at the line level — show at the function level only. |
