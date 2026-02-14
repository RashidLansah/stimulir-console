# Downloads Landing Page

This directory contains a tiny, dependency-free generator for the static landing page served at
`downloads.stimulir.com/` (S3 + CloudFront).

Design goals:
- Branded, mobile-first landing page with a clear macOS download CTA.
- Correct file sizes (derived from S3 object metadata, not CLI formatting).
- Changelog powered by GitHub Releases (single source of truth).

## How it works

CI (see `.github/workflows/release-macos.yml`) generates `index.html` by:
- Downloading `latest-mac.yml` to pick the preferred DMG for the CTA.
- Using `aws s3api head-object` on the DMG key to fetch authoritative size + last-modified.
- Fetching the latest GitHub Release via `gh api` to populate the changelog section.

Then CI uploads:
- `index.html` (no-cache)
- `icon-128.png` (immutable)

## Local usage

```bash
node downloads-site/build.mjs \
  --latestMeta /path/to/latest-meta.json \
  --release /path/to/release.json \
  --repo owner/repo \
  --out /tmp/index.html
```
