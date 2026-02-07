#!/bin/sh
set -e  # Exit on error, but not on unset variables (removed 'u' flag)

echo "[backend] running alembic migrations..."
# Try migrations, but don't fail if database is unreachable
if ! alembic upgrade head 2>&1; then
    echo "[backend] WARNING: migrations failed (database unreachable?), continuing anyway..."
fi

echo "[backend] starting uvicorn..."
UVICORN_ARGS="--host 0.0.0.0 --port 8000"
if [ "${UVICORN_RELOAD:-false}" = "true" ]; then
    UVICORN_ARGS="$UVICORN_ARGS --reload"
fi
exec uvicorn app.main:app $UVICORN_ARGS
