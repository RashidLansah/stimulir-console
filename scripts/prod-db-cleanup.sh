#!/usr/bin/env bash

set -euo pipefail

AWS_REGION="${AWS_REGION:-eu-west-2}"
SECRET_ID="${SECRET_ID:-stimulir-prod/backend/supabase}"
APPLY=0

usage() {
  cat <<'EOF'
Usage:
  ./scripts/prod-db-cleanup.sh [--apply] [--secret-id <id>] [--region <aws-region>]

Behavior:
  - Dry-run by default (prints candidate row counts only)
  - Use --apply to execute deletes

Notes:
  - Targets ephemeral/non-core tables only
  - Reads DATABASE_URL from AWS Secrets Manager secret JSON key: DATABASE_URL
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --apply)
      APPLY=1
      shift
      ;;
    --secret-id)
      SECRET_ID="${2:-}"
      shift 2
      ;;
    --region)
      AWS_REGION="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown argument: $1" >&2
      usage
      exit 1
      ;;
  esac
done

if ! command -v aws >/dev/null 2>&1; then
  echo "[ERROR] aws CLI is required" >&2
  exit 1
fi
if ! command -v psql >/dev/null 2>&1; then
  echo "[ERROR] psql is required" >&2
  exit 1
fi

DB_URL="$(
AWS_REGION="${AWS_REGION}" SECRET_ID="${SECRET_ID}" \
python3 - <<'PY'
import json
import os
import sys
import boto3

region = os.environ["AWS_REGION"]
secret_id = os.environ["SECRET_ID"]
client = boto3.client("secretsmanager", region_name=region)
secret = client.get_secret_value(SecretId=secret_id).get("SecretString", "")
if not secret:
    print("", end="")
    raise SystemExit(0)
obj = json.loads(secret)
url = (obj.get("DATABASE_URL") or "").strip().strip('"').strip("'")
if not url:
    print("", end="")
    raise SystemExit(0)
print(url.replace("postgresql+asyncpg://", "postgresql://", 1))
PY
)"

if [[ -z "${DB_URL}" ]]; then
  echo "[ERROR] DATABASE_URL not found in secret '${SECRET_ID}'" >&2
  exit 1
fi

read -r -d '' DRY_RUN_SQL <<'SQL' || true
WITH counts AS (
  SELECT 'engineering_oauth_states_expired' AS bucket, COUNT(*)::bigint AS n
  FROM engineering_oauth_states
  WHERE expires_at < now()

  UNION ALL
  SELECT 'signup_action_tokens_expired_or_used_7d', COUNT(*)::bigint
  FROM signup_action_tokens
  WHERE expires_at < now() OR (used_at IS NOT NULL AND used_at < now() - interval '7 days')

  UNION ALL
  SELECT 'notification_delivery_attempts_30d', COUNT(*)::bigint
  FROM notification_delivery_attempts
  WHERE created_at < now() - interval '30 days'

  UNION ALL
  SELECT 'notification_outbox_settled_30d', COUNT(*)::bigint
  FROM notification_outbox
  WHERE status IN ('sent','failed','dead_letter','skipped')
    AND updated_at < now() - interval '30 days'

  UNION ALL
  SELECT 'notifications_read_or_expired_60d', COUNT(*)::bigint
  FROM notifications
  WHERE (
      (is_read = true AND COALESCE(read_at, created_at) < now() - interval '60 days')
      OR (expires_at IS NOT NULL AND expires_at < now() - interval '7 days')
    )
    AND created_at < now() - interval '30 days'

  UNION ALL
  SELECT 'agent_debug_logs_30d', COUNT(*)::bigint
  FROM agent_debug_logs
  WHERE created_at < now() - interval '30 days'

  UNION ALL
  SELECT 'agent_tool_calls_for_old_chats_60d', COUNT(*)::bigint
  FROM agent_tool_calls tc
  JOIN agent_messages m ON m.id = tc.message_id
  JOIN agent_chats c ON c.id = m.chat_id
  WHERE c.status IN ('completed','failed')
    AND COALESCE(c.completed_at, c.created_at) < now() - interval '60 days'

  UNION ALL
  SELECT 'agent_messages_for_old_chats_60d', COUNT(*)::bigint
  FROM agent_messages m
  JOIN agent_chats c ON c.id = m.chat_id
  WHERE c.status IN ('completed','failed')
    AND COALESCE(c.completed_at, c.created_at) < now() - interval '60 days'

  UNION ALL
  SELECT 'agent_chats_old_closed_60d', COUNT(*)::bigint
  FROM agent_chats c
  WHERE c.status IN ('completed','failed')
    AND COALESCE(c.completed_at, c.created_at) < now() - interval '60 days'

  UNION ALL
  SELECT 'growth_worker_tasks_closed_30d', COUNT(*)::bigint
  FROM growth_worker_tasks
  WHERE status IN ('completed','failed','cancelled')
    AND COALESCE(completed_at, updated_at, created_at) < now() - interval '30 days'

  UNION ALL
  SELECT 'growth_analysis_tasks_closed_30d', COUNT(*)::bigint
  FROM growth_analysis_tasks
  WHERE status IN ('completed','failed')
    AND COALESCE(completed_at, created_at) < now() - interval '30 days'

  UNION ALL
  SELECT 'sync_telemetry_closed_90d', COUNT(*)::bigint
  FROM sync_telemetry
  WHERE status IN ('success','failed','partial')
    AND COALESCE(completed_at, started_at, created_at) < now() - interval '90 days'

  UNION ALL
  SELECT 'integration_alerts_resolved_90d', COUNT(*)::bigint
  FROM integration_alerts
  WHERE status = 'resolved'
    AND COALESCE(resolved_at, created_at) < now() - interval '90 days'

  UNION ALL
  SELECT 'engineering_sandbox_sessions_stale_30d', COUNT(*)::bigint
  FROM engineering_sandbox_sessions
  WHERE COALESCE(last_used_at, updated_at, created_at) < now() - interval '30 days'

  UNION ALL
  SELECT 'browser_context_requests_closed_30d', COUNT(*)::bigint
  FROM browser_context_requests
  WHERE status IN ('provided','declined','expired','needs_reauth')
    AND COALESCE(provided_at, expires_at, created_at) < now() - interval '30 days'

  UNION ALL
  SELECT 'browser_context_audit_logs_30d', COUNT(*)::bigint
  FROM browser_context_audit_logs
  WHERE created_at < now() - interval '30 days'
)
SELECT bucket, n
FROM counts
ORDER BY n DESC, bucket;
SQL

read -r -d '' APPLY_SQL <<'SQL' || true
BEGIN;

WITH del AS (
  DELETE FROM engineering_oauth_states
  WHERE expires_at < now()
  RETURNING 1
)
SELECT 'engineering_oauth_states_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM signup_action_tokens
  WHERE expires_at < now() OR (used_at IS NOT NULL AND used_at < now() - interval '7 days')
  RETURNING 1
)
SELECT 'signup_action_tokens_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM notification_delivery_attempts
  WHERE created_at < now() - interval '30 days'
  RETURNING 1
)
SELECT 'notification_delivery_attempts_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM notification_outbox
  WHERE status IN ('sent','failed','dead_letter','skipped')
    AND updated_at < now() - interval '30 days'
  RETURNING 1
)
SELECT 'notification_outbox_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH notif_candidates AS (
  SELECT id
  FROM notifications
  WHERE (
      (is_read = true AND COALESCE(read_at, created_at) < now() - interval '60 days')
      OR (expires_at IS NOT NULL AND expires_at < now() - interval '7 days')
    )
    AND created_at < now() - interval '30 days'
), del_attempts AS (
  DELETE FROM notification_delivery_attempts nda
  USING notification_outbox nox
  JOIN notif_candidates nc ON nc.id = nox.notification_id
  WHERE nda.outbox_id = nox.id
  RETURNING nda.id
), del_outbox AS (
  DELETE FROM notification_outbox nox
  USING notif_candidates nc
  WHERE nox.notification_id = nc.id
  RETURNING nox.id
), del_notifs AS (
  DELETE FROM notifications n
  USING notif_candidates nc
  WHERE n.id = nc.id
  RETURNING n.id
)
SELECT 'notifications_deleted' AS bucket, COUNT(*)::bigint AS n FROM del_notifs;

WITH old_chats AS (
  SELECT id
  FROM agent_chats
  WHERE status IN ('completed','failed')
    AND COALESCE(completed_at, created_at) < now() - interval '60 days'
), del_tools AS (
  DELETE FROM agent_tool_calls tc
  USING agent_messages m, old_chats c
  WHERE tc.message_id = m.id
    AND m.chat_id = c.id
  RETURNING tc.id
)
SELECT 'agent_tool_calls_deleted' AS bucket, COUNT(*)::bigint AS n FROM del_tools;

WITH old_chats AS (
  SELECT id
  FROM agent_chats
  WHERE status IN ('completed','failed')
    AND COALESCE(completed_at, created_at) < now() - interval '60 days'
), del_messages AS (
  DELETE FROM agent_messages m
  USING old_chats c
  WHERE m.chat_id = c.id
  RETURNING m.id
)
SELECT 'agent_messages_deleted' AS bucket, COUNT(*)::bigint AS n FROM del_messages;

WITH old_chats AS (
  SELECT id
  FROM agent_chats
  WHERE status IN ('completed','failed')
    AND COALESCE(completed_at, created_at) < now() - interval '60 days'
), del_debug AS (
  DELETE FROM agent_debug_logs l
  USING old_chats c
  WHERE l.chat_id = c.id
  RETURNING l.id
)
SELECT 'agent_debug_logs_by_chat_deleted' AS bucket, COUNT(*)::bigint AS n FROM del_debug;

WITH del AS (
  DELETE FROM agent_debug_logs
  WHERE created_at < now() - interval '30 days'
  RETURNING 1
)
SELECT 'agent_debug_logs_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH old_chats AS (
  SELECT id
  FROM agent_chats
  WHERE status IN ('completed','failed')
    AND COALESCE(completed_at, created_at) < now() - interval '60 days'
), del_chats AS (
  DELETE FROM agent_chats c
  USING old_chats oc
  WHERE c.id = oc.id
  RETURNING c.id
)
SELECT 'agent_chats_deleted' AS bucket, COUNT(*)::bigint AS n FROM del_chats;

WITH del AS (
  DELETE FROM growth_worker_tasks
  WHERE status IN ('completed','failed','cancelled')
    AND COALESCE(completed_at, updated_at, created_at) < now() - interval '30 days'
  RETURNING 1
)
SELECT 'growth_worker_tasks_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM growth_analysis_tasks
  WHERE status IN ('completed','failed')
    AND COALESCE(completed_at, created_at) < now() - interval '30 days'
  RETURNING 1
)
SELECT 'growth_analysis_tasks_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM sync_telemetry
  WHERE status IN ('success','failed','partial')
    AND COALESCE(completed_at, started_at, created_at) < now() - interval '90 days'
  RETURNING 1
)
SELECT 'sync_telemetry_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM integration_alerts
  WHERE status = 'resolved'
    AND COALESCE(resolved_at, created_at) < now() - interval '90 days'
  RETURNING 1
)
SELECT 'integration_alerts_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM engineering_sandbox_sessions
  WHERE COALESCE(last_used_at, updated_at, created_at) < now() - interval '30 days'
  RETURNING 1
)
SELECT 'engineering_sandbox_sessions_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM browser_context_audit_logs
  WHERE created_at < now() - interval '30 days'
  RETURNING 1
)
SELECT 'browser_context_audit_logs_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

WITH del AS (
  DELETE FROM browser_context_requests
  WHERE status IN ('provided','declined','expired','needs_reauth')
    AND COALESCE(provided_at, expires_at, created_at) < now() - interval '30 days'
  RETURNING 1
)
SELECT 'browser_context_requests_deleted' AS bucket, COUNT(*)::bigint AS n FROM del;

COMMIT;
SQL

echo "[INFO] Secret ID: ${SECRET_ID}"
echo "[INFO] Region: ${AWS_REGION}"

echo "[INFO] Dry-run candidates:"
psql "${DB_URL}" -v ON_ERROR_STOP=1 -X -c "${DRY_RUN_SQL}"

if [[ "${APPLY}" -eq 1 ]]; then
  echo "[INFO] Applying cleanup..."
  psql "${DB_URL}" -v ON_ERROR_STOP=1 -X -c "${APPLY_SQL}"
  echo "[INFO] Post-apply verification:"
  psql "${DB_URL}" -v ON_ERROR_STOP=1 -X -c "${DRY_RUN_SQL}"
else
  echo "[INFO] Dry-run only. Re-run with --apply to execute deletes."
fi
