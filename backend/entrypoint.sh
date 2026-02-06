#!/bin/sh
set -e  # Exit on error, but not on unset variables (removed 'u' flag)

echo "[backend] running alembic migrations..."
# Try migrations, but don't fail if database is unreachable
if ! alembic upgrade head 2>&1; then
    echo "[backend] WARNING: migrations failed (database unreachable?), continuing anyway..."
fi

echo "[backend] starting uvicorn..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

