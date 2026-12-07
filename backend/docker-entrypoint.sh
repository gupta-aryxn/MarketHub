#!/bin/sh
set -e

if [ "${RUN_MIGRATIONS_ON_START:-false}" = "true" ]; then
    echo "Running Alembic database migrations..."
    alembic upgrade head
fi

exec "$@"
