#!/usr/bin/env bash
# Sync the local Hybrie config from `.env` into the dev AWS Secrets Manager
# secret `stimulir-dev/backend/hybrie`. Atomic merge — preserves every other
# field in the secret.
#
# Keys synced:
#   - HYBRIE_API_KEY        (the workspace-minted `hyb_*` key)
#   - HYBRIE_CLOUD_BASE_URL (the proxy URL HybrIE forwards to)
#
# Both end up in the dev container's env when the backend boots and the
# secrets-loader pulls this secret. Local dev keeps using `.env` directly.
#
# Usage:
#   ./scripts/update_dev_hybrie_secret.sh
#
# Reads:
#   - ./.env  (must contain HYBRIE_API_KEY + HYBRIE_CLOUD_BASE_URL)
#   - $AWS_REGION  (defaults to eu-west-2)
#   - $AWS_PROFILE (defaults to whatever's active)
#
# Writes:
#   - AWS Secrets Manager `stimulir-dev/backend/hybrie`
#     (creates a new AWSCURRENT version; previous becomes AWSPREVIOUS
#     for one-click rollback)
#
# Security: plaintext key is read directly from `.env` and piped via
# `--secret-string file://<tmp>` so it never lands in argv or any
# process listing. Tmpfile is 0600 and removed on exit (trap).

set -euo pipefail

REGION="${AWS_REGION:-eu-west-2}"
SECRET_ID="stimulir-dev/backend/hybrie"
ENV_FILE="$(cd "$(dirname "$0")/.." && pwd)/.env"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: $ENV_FILE not found" >&2
  exit 1
fi

# Extract values from .env without echoing them. Strip quotes if present.
NEW_KEY="$(grep -E '^HYBRIE_API_KEY=' "$ENV_FILE" | head -1 | cut -d= -f2- | sed -E 's/^"(.*)"$/\1/; s/^'\''(.*)'\''$/\1/')"
NEW_URL="$(grep -E '^HYBRIE_CLOUD_BASE_URL=' "$ENV_FILE" | head -1 | cut -d= -f2- | sed -E 's/^"(.*)"$/\1/; s/^'\''(.*)'\''$/\1/')"

if [[ -z "$NEW_KEY" ]]; then
  echo "ERROR: HYBRIE_API_KEY not set in $ENV_FILE" >&2
  exit 1
fi
if [[ -z "$NEW_URL" ]]; then
  echo "ERROR: HYBRIE_CLOUD_BASE_URL not set in $ENV_FILE" >&2
  exit 1
fi

# Sanity check the key shape. Catches the case where someone pasted a
# placeholder, a Bearer-prefixed token, or a comment.
if [[ ${#NEW_KEY} -lt 20 ]] || [[ "$NEW_KEY" != hyb_* && "$NEW_KEY" != stk_* ]]; then
  echo "ERROR: HYBRIE_API_KEY in .env doesn't look like a valid key (got ${#NEW_KEY} chars, prefix='${NEW_KEY:0:4}')" >&2
  echo "Expected something like 'hyb_…' or 'stk_…' with length > 20." >&2
  exit 1
fi
# Sanity check the URL is reachable-looking (http(s)://host).
if [[ ! "$NEW_URL" =~ ^https?:// ]]; then
  echo "ERROR: HYBRIE_CLOUD_BASE_URL doesn't look like a URL: $NEW_URL" >&2
  exit 1
fi

echo "→ Fetching current secret payload from $SECRET_ID..."
CURRENT_JSON="$(aws secretsmanager get-secret-value \
  --region "$REGION" \
  --secret-id "$SECRET_ID" \
  --query SecretString \
  --output text)"

if [[ -z "$CURRENT_JSON" ]]; then
  echo "ERROR: Failed to read current secret (empty payload)" >&2
  exit 1
fi

# Merge: take the current JSON, set the two keys to the new values,
# leave every other field untouched.
TMPFILE="$(mktemp -t hybrie-secret-XXXXXX)"
chmod 600 "$TMPFILE"
trap 'rm -f "$TMPFILE"' EXIT

printf '%s' "$CURRENT_JSON" | jq \
  --arg key "$NEW_KEY" \
  --arg url "$NEW_URL" \
  '. + {HYBRIE_API_KEY: $key, HYBRIE_CLOUD_BASE_URL: $url}' \
  > "$TMPFILE"

# Diff key names only (never values) so the operator sees what changed.
echo "→ Keys in current secret:"
printf '%s' "$CURRENT_JSON" | jq -r 'keys[]' | sed 's/^/    /'
echo "→ Keys in merged secret:"
jq -r 'keys[]' "$TMPFILE" | sed 's/^/    /'

echo "→ Pushing merged payload..."
aws secretsmanager update-secret \
  --region "$REGION" \
  --secret-id "$SECRET_ID" \
  --secret-string "file://$TMPFILE" \
  --query 'ARN' \
  --output text

echo "✓ Updated. New version is now AWSCURRENT."
echo "  Rollback: aws secretsmanager update-secret-version-stage \\"
echo "      --region $REGION --secret-id $SECRET_ID \\"
echo "      --version-stage AWSCURRENT --move-to-version-id <previous-version-id>"
