#!/bin/sh
set -e

echo "[backend] running alembic migrations..."
# Migrations must run against the runtime DATABASE_URL (often injected at runtime).
# We retry a few times to handle transient DNS/network hiccups on startup.
attempt=1
max_attempts="${ALEMBIC_MAX_ATTEMPTS:-8}"
sleep_seconds="${ALEMBIC_RETRY_SLEEP_SECONDS:-2}"
while :; do
    if alembic upgrade head 2>&1; then
        break
    fi

    if [ "$attempt" -ge "$max_attempts" ]; then
        echo "[backend] WARNING: migrations failed after $attempt attempts, continuing anyway..."
        break
    fi

    echo "[backend] migrations failed (attempt $attempt/$max_attempts); retrying in ${sleep_seconds}s..."
    attempt=$((attempt + 1))
    sleep "$sleep_seconds"
    if [ "$sleep_seconds" -lt 30 ]; then
        sleep_seconds=$((sleep_seconds * 2))
        if [ "$sleep_seconds" -gt 30 ]; then
            sleep_seconds=30
        fi
    fi
done

APP_ROLE=${APP_ROLE:-api}
echo "[backend] APP_ROLE=$APP_ROLE"

if [ "${AGENT_OS_RUNTIME_ENABLED:-true}" != "false" ] \
    && { [ "$APP_ROLE" = "api" ] || [ "$APP_ROLE" = "all" ]; } \
    && [ -d /app/agent-os-runtime ] \
    && [ ! -d /app/agent-os-runtime/node_modules ]; then
    echo "[backend] installing embedded Agent OS runtime dependencies..."
    npm --prefix /app/agent-os-runtime ci
fi

if [ "$APP_ROLE" != "api" ] && [ "$APP_ROLE" != "all" ]; then
    echo "[backend] starting role runner..."
    exec python -m app.role_runner
fi

echo "[backend] starting uvicorn..."
UVICORN_ARGS="--host 0.0.0.0 --port 8000 --workers 1"

if [ "${UVICORN_PROXY_HEADERS:-true}" != "false" ]; then
    # The public ALB terminates TLS before forwarding HTTP to ECS. Trusting the
    # ALB's forwarded proto keeps FastAPI/Starlette redirects on https://.
    export FORWARDED_ALLOW_IPS="${FORWARDED_ALLOW_IPS:-${UVICORN_FORWARDED_ALLOW_IPS:-*}}"
    UVICORN_ARGS="$UVICORN_ARGS --proxy-headers"
fi

if [ "${UVICORN_RELOAD:-false}" = "true" ]; then
    UVICORN_ARGS="$UVICORN_ARGS --reload"
fi

echo "[backend] UVICORN_ARGS=$UVICORN_ARGS"
exec uvicorn app.main:app $UVICORN_ARGS
