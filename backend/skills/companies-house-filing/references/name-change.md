# NM01 — Change of company name by special resolution

Changes the registered legal name of the company. Different from trading name changes, which don't require any Companies House filing. NM01 is £8 via WebFiling (£10 paper, £30 same-day). Warn the user about the fee.

## Precursor — the special resolution

A name change by special resolution requires:

1. A written or at-meeting resolution passed by shareholders holding at least 75% of voting rights.
2. The resolution must be filed at Companies House on **form RES15** (or as a PDF if filed with other papers). In practice, WebFiling bundles the resolution-copy with the NM01 — you upload or type the resolution text as part of the NM01 flow.
3. The new name must comply with name rules:
   - Not identical or "too like" an existing registered name (check via the public register's name availability tool first)
   - Must end in a valid suffix: `Limited`, `Ltd`, `Public Limited Company`, `PLC`, or a Welsh/translation equivalent
   - Not contain "sensitive" words without approval (e.g. `British`, `Royal`, `Bank`, `Chartered`, `Insurance`)
   - Not offensive or misleading

Check the name is available first: `https://find-and-update.company-information.service.gov.uk/search/companies?q=<NEW+NAME>`.

## Steps

1. From the company overview on WebFiling, choose **"Change of name by special resolution (NM01)"**.
2. Enter the new proposed name, including the suffix.
3. Date of resolution.
4. Upload or type the text of the special resolution.
5. Payment — £8 via card. Pause for user to enter card details.
6. Confirm with user, submit.

Reference `#115-XXXXXX`. Companies House processes NM01 normally within 24 hours. On acceptance they issue a **Certificate of Incorporation on Change of Name**, which is what makes the change legally effective. Until that certificate is issued, the old name remains the legal name.

## After the change takes effect

- The company number stays the same.
- Historical filings remain under the old name but the register shows the new name and a "Previous name" entry for the old one.
- The user should update bank accounts, domain registrars, contracts, stationery, VAT/HMRC records, and anywhere else the legal name appears.

## Other name-change routes (not NM01)

- **NM02** — Change of name by means provided for in articles.
- **NM03** — Change of name by resolution of directors (specific narrow cases, e.g. name too similar to existing registered name within 12 months of incorporation).
- **NM04** — Change of name conditional on event.
- **NM05** — Notice of change of name by other means.
- **NM06** — Application to change name.

These are rarer; default to NM01 unless the user indicates they have specific articles provisions or a directors' resolution route.
