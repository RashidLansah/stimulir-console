#!/usr/bin/env bash
set -euo pipefail

API_URL="${API_URL:-http://localhost:8000}"
TOKEN="${TOKEN:-}"
REQUEST_ID="${REQUEST_ID:-}"

if [[ -z "$TOKEN" || -z "$REQUEST_ID" ]]; then
  echo "Usage: TOKEN=<jwt> REQUEST_ID=<browser_context_request_id> $0"
  exit 1
fi

echo "[1/3] Starting takeover for request $REQUEST_ID"
curl -sS -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  "$API_URL/api/v1/browser-context/$REQUEST_ID/takeover/start" | jq .

echo "[2/3] Completing takeover and resuming automation"
curl -sS -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"context_metadata":{"source":"smoke_script"}}' \
  "$API_URL/api/v1/browser-context/$REQUEST_ID/takeover/complete" | jq .

echo "[3/3] Fetching context request state"
curl -sS \
  -H "Authorization: Bearer $TOKEN" \
  "$API_URL/api/v1/browser-context/$REQUEST_ID" | jq '{id, status, provided_at, context_metadata}'

echo "Smoke test completed"
