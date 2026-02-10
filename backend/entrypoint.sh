#!/bin/sh
set -e

echo "[backend] running alembic migrations..."
if ! alembic upgrade head 2>&1; then
    echo "[backend] WARNING: migrations failed (database unreachable?), continuing anyway..."
fi

echo "[backend] starting uvicorn..."
UVICORN_ARGS="--host 0.0.0.0 --port 8000 --workers 1"

if [ "${UVICORN_RELOAD:-false}" = "true" ]; then
    UVICORN_ARGS="$UVICORN_ARGS --reload"
fi

echo "[backend] UVICORN_ARGS=$UVICORN_ARGS"
exec uvicorn app.main:app $UVICORN_ARGS
