# Downloads Landing Page

This directory contains a tiny, dependency-free generator for the static landing page served at
`downloads.stimulir.com/` (S3 + CloudFront).

Design goals:
- Branded, mobile-first landing page with a clear macOS download CTA.
- Correct file sizes (derived from S3 object metadata, not CLI formatting).
- Changelog powered by GitHub Releases (single source of truth).

## How it works

CI (see `.github/workflows/release-macos.yml`) generates `index.html` by:
- Listing the downloads S3 bucket via `aws s3api list-objects-v2` (captures authoritative `Size`).
- Downloading `latest-mac.yml` (if present) to pick the preferred DMG for the CTA.
- Fetching the latest GitHub Release via `gh api` to populate the changelog section.

Then CI uploads:
- `index.html` (no-cache)
- `icon-128.png` (immutable)

## Local usage

```bash
node downloads-site/build.mjs \
  --objects /path/to/objects.json \
  --latestMac /path/to/latest-mac.yml \
  --release /path/to/release.json \
  --repo owner/repo \
  --out /tmp/index.html
```
