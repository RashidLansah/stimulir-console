# Tooling

What to use to validate, edit, and debug iXBRL. Self-building the whole tag pipeline from scratch is ambitious — for most filers, a commercial tool is the right default.

## Validators

### Arelle (free, open source, Python)

The de-facto open validator. Drives the same XBRL conformance suite as paid tools, plus HMRC and FRC-specific extensions when the right plugin is loaded.

Install:

```bash
pip install arelle-release
```

Basic CLI validation:

```bash
python -m arelle.CntlrCmdLine \
    --file <PATH_TO_IXBRL> \
    --validate \
    --package <PATH_TO_FRC_TAXONOMY_PACKAGE.zip> \
    --logFile /tmp/arelle.log
```

Exit code 0 = pass, non-zero = failures. The log lists every error and warning with file+line references.

Useful flags:

- `--plugin validate/HMRC` — loads HMRC's extra business-rule plugin (if available in your Arelle build).
- `--efm-pragmatic` — relaxes SEC-specific rules not relevant to UK filing (off by default, safe to leave off for UK).
- `--utr` — enables the Units Registry check (unit consistency).
- `--disclosureSystem UK-HMRC` — applies UK HMRC disclosure rules specifically.

### FRC taxonomy packages

Official taxonomy packages for offline validation are at:

```
https://xbrl.frc.org.uk/
```

Each year's suite is a downloadable `.zip` (e.g. `FRC_Taxonomies_2023-01-01.zip`). Unzip once, point Arelle at it via `--package`, and every schema/linkbase reference in your iXBRL resolves without network access.

### HMRC CT validation (live service)

HMRC's CT Online submission endpoint runs its own validator that *exceeds* Arelle's checks — dimensional cross-references, MTL coverage, CT600 ↔ attachment period reconciliation. You can't run this offline.

In practice:
- Pass Arelle first.
- Submit via `corporation-tax` skill — if HMRC rejects, the response lists the specific rules failed, which then feed back into fixes here.

### Companies House validator

Companies House runs a schema + business-rule pass on ingestion. Less public-facing than HMRC's. If a full-accounts upload is rejected, the service returns a rejection code; `companies-house-filing` surfaces these and they usually map to one of the errors in `validation-errors.md`.

## Editors

### Visual Studio Code

XHTML syntax highlighting works out of the box. Useful extensions:

- **XML Tools** — pretty-print, XPath queries across the file.
- **Red Hat XML** — schema-aware if you've loaded taxonomy `.xsd` files.

For large files (>5k lines of XHTML), use the folded view to collapse `<ix:header>`.

### Arelle GUI

Arelle ships with a desktop GUI that visualises:

- The taxonomy concept tree (drill down to find a QName).
- The infoset of your tagged file (every fact, context, unit, with resolved values).
- Calculation-linkbase reconciliation (green/red for passing/failing sums).

Good for ad-hoc exploration; not good for scripted/CI pipelines.

## Commercial tools (when to reach for them)

Honest take: if you're producing more than ~5 sets of accounts a year, buy a tool. Self-tagging each set is an hour minimum after the first; a tool does it in seconds.

| Tool | Strength | Typical use |
|------|----------|-------------|
| **TaxCalc** | UK-focused, small-practice pricing | 1-20 client practices |
| **Digita (Thomson Reuters)** | End-to-end practice suite | Mid-size firms |
| **IRIS** | Dominant in UK mid-market | Mid-size to large firms |
| **CCH (Wolters Kluwer)** | Feature depth, integrations | Larger firms |
| **FreeAgent** | SME-friendly, integrates with bank feeds | Contractor / freelancer Ltd |
| **Xero Tax** | Xero-stack integration | Xero-native practices |

All of the above handle taxonomy selection, tag mapping, and Arelle-equivalent validation internally. The user doesn't touch iXBRL directly.

## Programmatic tagging (building a tool)

If the goal is to *build* a tagging engine (e.g. inside `stimulir-console`), the hard parts are:

1. **Parsing the source accounts** — usually from a tabular format (spreadsheet, JSON, DB rows) rather than narrative PDF.
2. **Concept mapping** — a lookup from internal chart-of-accounts codes to taxonomy QNames. The 40-60 core tags in `core-tagging-patterns.md` are the baseline; the long tail needs per-client mapping or a rules engine.
3. **Context generation** — period + entity + dimension segments. Dimensions are where naive generators break.
4. **XHTML assembly** — templating engine (Jinja2, Handlebars) against a skeleton. Keep the skeleton in source control.
5. **Validation loop** — pipe the output through Arelle in a subprocess, parse the log, surface failures to the UI.

Rough scale of effort: 2-4 engineer-weeks for a micro-entity-only FRS 105 pipeline that handles 80% of cases. 3-6 engineer-months for a full FRS 102 + CT comp pipeline that competes with commercial offerings. Most of the latter is edge cases (dimensions, multi-period, restatements).

## Reference files to keep locally

- FRC 2023 taxonomy package zip.
- Arelle installation (as a venv under the project).
- One known-good iXBRL file per taxonomy (FRS 105 micro, FRS 102 Section 1A, FRS 102 full) as a diff baseline.
- HMRC CT comp schema reference.

Update these annually when a new FRC taxonomy suite is released (usually January). The entry-point URIs change, a handful of concepts move or get added, and you re-pin the known-good baselines.

## Debugging iXBRL inside Electron / webview

If you're rendering the tagged XHTML inside a preview pane (e.g. the Stimulir Console accounts preview), Chromium will happily render iXBRL as HTML — `<ix:*>` elements are styled via CSS and the data is invisible to the user by design. Don't be confused when the preview "looks fine" but validation fails — the browser is not a validator.

To preview the *tagged* data visually, use Arelle's GUI with the "Table linkbase" view or a commercial iXBRL viewer (e.g. CoreFiling Seahorse).
