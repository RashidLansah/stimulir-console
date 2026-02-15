#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  ./scripts/release-tag.sh X.Y.Z

Creates and pushes a release tag vX.Y.Z to origin.

Safety checks:
- must be run from repo root
- working tree must be clean
- main must be checked out and up to date with origin/main
- tag must not already exist locally or on origin

Example:
  ./scripts/release-tag.sh 0.1.3
EOF
}

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  usage
  exit 0
fi

VERSION="${1:-}"
if [ -z "$VERSION" ]; then
  usage
  exit 2
fi

if ! [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "ERROR: version must be semver X.Y.Z (got: $VERSION)" >&2
  exit 2
fi

TAG="v$VERSION"

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$ROOT" ]; then
  echo "ERROR: not in a git repo" >&2
  exit 2
fi

if [ "$PWD" != "$ROOT" ]; then
  echo "ERROR: run from repo root: $ROOT" >&2
  exit 2
fi

BRANCH="$(git branch --show-current)"
if [ "$BRANCH" != "main" ]; then
  echo "ERROR: must be on main (current: $BRANCH)" >&2
  exit 2
fi

if [ -n "$(git status --porcelain)" ]; then
  echo "ERROR: working tree is not clean. Commit or stash changes first." >&2
  git status --short >&2
  exit 2
fi

git fetch origin main --tags --quiet

LOCAL_HEAD="$(git rev-parse HEAD)"
REMOTE_HEAD="$(git rev-parse origin/main)"
if [ "$LOCAL_HEAD" != "$REMOTE_HEAD" ]; then
  echo "ERROR: main is not up to date with origin/main." >&2
  echo "  local:  $LOCAL_HEAD" >&2
  echo "  remote: $REMOTE_HEAD" >&2
  echo "Run: git pull --ff-only" >&2
  exit 2
fi

if git rev-parse "$TAG" >/dev/null 2>&1; then
  echo "ERROR: tag already exists locally: $TAG" >&2
  exit 2
fi

if git ls-remote --tags origin "$TAG" | grep -q "$TAG"; then
  echo "ERROR: tag already exists on origin: $TAG" >&2
  exit 2
fi

echo "Tagging HEAD $(git rev-parse --short HEAD) as $TAG"
git tag -a "$TAG" -m "$TAG"
git push origin "$TAG"

echo "OK: pushed $TAG"
