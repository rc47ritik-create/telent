#!/usr/bin/env sh
set -eu

# Run Alembic migrations only when explicitly enabled for single-replica automation.
if [ "${RUN_MIGRATIONS_ON_STARTUP:-false}" = "true" ]; then
  echo "Running Alembic migrations..."
  alembic upgrade head
fi

exec uvicorn app.main:create_app \
  --factory \
  --host "${HOST:-0.0.0.0}" \
  --port "${PORT:-8000}" \
  --workers "${WORKERS:-1}" \
  --no-access-log \
  --proxy-headers
