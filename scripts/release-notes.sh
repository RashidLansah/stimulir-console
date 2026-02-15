#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  ./scripts/release-notes.sh [from_tag] [to_ref]

Prints a markdown "facts bundle" for agent-driven release notes.
This script does NOT generate prose release notes; it gathers the raw inputs:
- compare range
- commits
- inferred PR numbers (from commit subjects like "... (#123)")

Defaults:
- from_tag: latest semver tag matching vX.Y.Z
- to_ref: HEAD

Examples:
  ./scripts/release-notes.sh
  ./scripts/release-notes.sh v0.1.2
  ./scripts/release-notes.sh v0.1.2 main
EOF
}

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  usage
  exit 0
fi

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$ROOT" ]; then
  echo "ERROR: not in a git repo" >&2
  exit 2
fi

FROM_TAG="${1:-}"
TO_REF="${2:-HEAD}"

if [ -z "${FROM_TAG}" ]; then
  FROM_TAG="$(git describe --tags --abbrev=0 --match 'v[0-9]*.[0-9]*.[0-9]*' 2>/dev/null || true)"
fi

if [ -z "${FROM_TAG}" ]; then
  echo "ERROR: no previous semver tag found (vX.Y.Z). Provide an explicit from_tag." >&2
  exit 2
fi

if ! git rev-parse "$FROM_TAG" >/dev/null 2>&1; then
  echo "ERROR: from_tag not found: $FROM_TAG" >&2
  exit 2
fi

if ! git rev-parse "$TO_REF" >/dev/null 2>&1; then
  echo "ERROR: to_ref not found: $TO_REF" >&2
  exit 2
fi

FROM_SHA="$(git rev-parse "$FROM_TAG")"
TO_SHA="$(git rev-parse "$TO_REF")"
NOW_UTC="$(date -u +'%Y-%m-%dT%H:%M:%SZ')"

REMOTE_URL="$(git config --get remote.origin.url || true)"
REPO_SLUG=""
if [[ "$REMOTE_URL" =~ github\.com[:/]+([^/]+/[^/.]+)(\.git)?$ ]]; then
  REPO_SLUG="${BASH_REMATCH[1]}"
fi

COMPARE_URL=""
if [ -n "$REPO_SLUG" ]; then
  COMPARE_URL="https://github.com/${REPO_SLUG}/compare/${FROM_TAG}...${TO_SHA}"
fi

echo "# Release Notes Facts"
echo
echo "- Range: \\`${FROM_TAG}..${TO_REF}\\`"
echo "- From: \\`${FROM_SHA}\\`"
echo "- To: \\`${TO_SHA}\\`"
echo "- Generated: \\`${NOW_UTC}\\`"
if [ -n "$COMPARE_URL" ]; then
  echo "- Compare: ${COMPARE_URL}"
fi
echo

echo "## Commits"
git log --no-merges --pretty=format:'- %s (%h)' "${FROM_TAG}..${TO_REF}" || true
echo

echo "## Inferred PRs"
PRS_RAW="$(git log --no-merges --pretty=format:'%s' "${FROM_TAG}..${TO_REF}" \
  | sed -nE 's/.*\(#([0-9]+)\).*/\1/p' \
  | sort -n \
  | uniq)"

if [ -z "$PRS_RAW" ]; then
  echo "- (none inferred from commit subjects)"
  exit 0
fi

echo "$PRS_RAW" | while read -r pr; do
  [ -z "$pr" ] && continue
  if command -v gh >/dev/null 2>&1 && [ -n "$REPO_SLUG" ]; then
    # Best-effort: if gh is authenticated, include title + url.
    set +e
    JSON="$(gh pr view "$pr" --repo "$REPO_SLUG" --json title,url,labels 2>/dev/null)"
    STATUS=$?
    set -e
    if [ $STATUS -eq 0 ] && [ -n "$JSON" ]; then
      TITLE="$(python3 - <<'PY'
import json,sys
o=json.loads(sys.stdin.read())
print(o.get('title','').strip())
PY
      <<<"$JSON")"
      URL="$(python3 - <<'PY'
import json,sys
o=json.loads(sys.stdin.read())
print(o.get('url','').strip())
PY
      <<<"$JSON")"
      echo "- #$pr: $TITLE ($URL)"
    else
      echo "- #$pr"
    fi
  else
    echo "- #$pr"
  fi
done
