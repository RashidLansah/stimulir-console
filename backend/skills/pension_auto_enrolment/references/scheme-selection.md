# Scheme selection — picking and integrating a qualifying scheme

Any scheme the employer uses for AE must be a **qualifying scheme**: registered with HMRC, tax-advantaged, and meeting the minimum contribution / benefit rules. For 95% of small employers in the UK the practical choice is between four master trusts — NEST, The People's Pension, Smart Pension, and either Aviva Workplace or Standard Life Workplace.

## The shortlist (master trusts and insurer workplace schemes)

| Provider | Type | Setup cost | Annual management charge (AMC) | Tax relief basis | API/integration |
|----------|------|------------|-------------------------------|------------------|-----------------|
| **NEST** | Master trust (statutory) | Free | 0.3% AMC + 1.8% contribution charge | Relief at source (RAS) | REST API (mature) |
| **The People's Pension** | Master trust (B&CE) | Free or £500 setup | 0.5% AMC (sliding scale) | Net pay arrangement (NPA) | SFTP file upload (no REST) |
| **Smart Pension** | Master trust | Free | 0.75% AMC | Both, configurable | REST API (modern) |
| **Aviva Workplace** | GPP / insurer | Free, usually | 0.4-0.6% AMC | RAS | Portal-only for SMEs; API for larger |
| **Standard Life Workplace** | GPP / insurer | Free, often | 0.5-0.8% AMC | Both, configurable | Portal-only for SMEs; API for larger |

All five are "qualifying schemes" under the AE legislation. All accept the statutory minimum contributions (3%/5%). The choice is about cost, service, member experience, and how easy the scheme is to run.

## NEST — the default

NEST (National Employment Savings Trust) was set up by statute as the safety-net provider — NEST is required to accept any UK employer that applies, regardless of size or workforce profile. Most small and micro employers end up here.

**Pros**:

- Free setup, no minimum employer.
- Mature REST API for enrolment, contributions, member updates.
- Well-understood by payroll software — every UK payroll vendor integrates with NEST out of the box.
- Member portal and app are reasonable.

**Cons**:

- The 1.8% contribution charge (levied on every new contribution, forever) is unusual — most other providers have only an AMC. For a worker with 40 years of contributions ahead, this adds up.
- Investment choice is limited (8 funds in the core range).
- NEST is a big ship; service can be impersonal at low tiers.

**API**: REST, base URL `https://api.nestpensions.org.uk/`. Key endpoints:

- `POST /employer/{employer_id}/members` — enrol a member.
- `POST /employer/{employer_id}/contributions` — submit a contribution schedule (batched per pay period).
- `GET /employer/{employer_id}/members/{member_id}` — retrieve status.
- `POST /employer/{employer_id}/opt-outs` — record opt-out confirmations received from members.

Auth: OAuth 2.0 client credentials with `<NEST_CLIENT_ID>` / `<NEST_CLIENT_SECRET>`. Employer ID (`<EMPLOYER_ID>`) is assigned at setup. The `<PAPDI>` for Declaration of Compliance is separate — NEST calls it the "employer pension scheme reference" and issues it by email on activation.

## The People's Pension — SFTP-driven

Run by B&CE, a not-for-profit. Popular with construction and industries where B&CE already has member relationships.

**Pros**:

- No contribution charge, just the AMC.
- Good member experience, responsive support.
- Strong workplace savings ecosystem (can bundle with ISA, lifetime savings).

**Cons**:

- **No public REST API**. Integration is via SFTP upload of CSV contribution files in a defined format. Works fine but is more brittle than an API.
- SFTP files go to `sftp://upload.bandce.co.uk/` with scheduled cron uploads.
- Net pay arrangement only — which is fine for most, but low-earning workers below the personal allowance lose the tax relief they'd get under RAS.

**SFTP file format** (abridged):

```
RecordType,NINumber,Surname,Forename,DOB,StartDate,Earnings,EmployerContribution,WorkerContribution,...
NJ,AB123456C,Smith,Jane,1990-05-12,2024-03-01,2500.00,75.00,125.00,...
CO,AB123456C,Smith,Jane,,,,75.00,125.00,...
```

`NJ` = new joiner, `CO` = contribution only, `OO` = opt-out notification. Full field spec is in the People's Pension employer handbook; the provider issues a bespoke file spec per employer group.

## Smart Pension — modern API

A newer master trust (founded 2014). Built API-first, and it shows — the integration experience is the cleanest of the four.

**Pros**:

- Modern REST API with OpenAPI spec.
- Slick employer and member portals.
- Automates opt-out notifications back to the employer in near real-time.
- Choice of RAS or NPA at the scheme level.

**Cons**:

- Higher AMC (0.75% typical) than NEST or People's Pension at low balances.
- Less established — smaller funds under management, shorter track record.

**API**: REST, base URL `https://api.smartpension.co.uk/v1/`. Key endpoints:

- `POST /employers/{id}/members` — enrol.
- `POST /employers/{id}/payroll_runs` — submit a pay period's contributions (a batch of members' contributions in one call).
- `GET /employers/{id}/members/{member_id}/opt_out` — check opt-out status.

Auth: bearer token from `<SMART_API_KEY>`. The `<PAPDI>` is a UUID like `abc12345-6789-...` and is on the employer dashboard at `https://employer.smartpension.co.uk/`.

## Aviva / Standard Life Workplace — for larger employers

Both are group personal pensions (GPPs) run by insurers. Common in mid-market and larger employers (50+ staff) that want brand recognition and bundled services (e.g. death-in-service, PMI).

**Pros**:

- Strong investment choice and fund range.
- Integrated with broader insurer products (protection, investments, advice).
- Good employer service at the account-managed tier.

**Cons**:

- Setup and onboarding take weeks, not days.
- Portal-driven integration for most SMEs — no REST API unless you're large enough to get account-managed status.
- AMC varies widely by employer size and negotiation; small employers can pay 0.8%+, large employers down to 0.3%.

For this skill, treat Aviva and Standard Life as portal-only: member enrolment and contribution posting via the employer portal (screen automatable via Claude in Chrome but brittle).

## Picking a provider — decision guide

Rough decision tree for a typical small employer:

```
Headcount 1-5?
  ├── Cost-sensitive and want API → NEST (despite contribution charge)
  └── Want premium member experience → Smart Pension

Headcount 5-20?
  ├── Manual payroll / accountant runs it → People's Pension (SFTP fits batched workflows)
  ├── Modern payroll software / want API → Smart Pension or NEST
  └── Construction / B&CE-adjacent → The People's Pension

Headcount 20-50?
  ├── Want to bundle with PMI / death-in-service → Aviva or Standard Life
  └── Otherwise → Smart Pension or NEST

Headcount 50+?
  ├── Insurer workplace scheme via broker/EBC → Aviva or Standard Life
  └── Stay on master trust → Smart Pension for API quality
```

None of these are wrong answers. The AE minimum is identical across all providers; the differentiator is cost to the member (AMC + charges) and admin burden on the employer.

## Scheme vs certification basis

Independent of provider, the scheme is run on one of four contribution bases:

- **Qualifying earnings (Set 1 / default)** — 3% / 5% on £6,240-£50,270 band.
- **Set 2 — pensionable pay** — 4% / 5% on pensionable pay (9% total) with the 85% test.
- **Set 3 — basic pay** — 3% / 4% on basic pay (7% total).

See `references/contribution-rates.md` for certification detail. Master trusts support all three but default to qualifying earnings. Tell the provider which basis at setup; it affects every contribution calculation going forward.

## Switching providers

Common after a rate review (e.g. NEST's 1.8% contribution charge becomes painful at scale) or a change in scheme features. Process:

1. Set up the new scheme with the new provider. Get the new `<PAPDI>`.
2. Write to all active members explaining the change, the new scheme's details, and the transfer process for existing pot value.
3. Stop new contributions to the old scheme on a cutover date.
4. Start new contributions to the new scheme from that date.
5. Optionally: bulk-transfer existing pot values from old to new (members can usually opt out of the transfer if they prefer to leave their old pot where it is).
6. Update the Declaration of Compliance / re-declaration at the next filing to reflect the new scheme.

The **duties start date and re-enrolment cycle do not change** when switching providers. Only the scheme details change.

## What to capture per scheme

In the employer's AE records, store:

- Provider name
- Scheme name
- Employer pension scheme reference (`<PAPDI>`)
- Contribution basis (Set 1/2/3 and percentage rates)
- Tax relief mechanism (RAS or NPA)
- Effective date of the scheme
- API/SFTP credentials reference (not the credentials themselves — reference a secrets vault)
- Scheme certificate (if certified) and the 12/18-month horizon it covers

Keep for the life of the employer + 6 years after cessation.
