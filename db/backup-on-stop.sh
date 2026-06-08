#!/bin/bash
set -e

backup() {
    echo "=== Taking database backup before shutdown ==="
    if pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q 2>/dev/null; then
        pg_dump -U "$POSTGRES_USER" --data-only --inserts "$POSTGRES_DB" > /backup/backup.sql
        echo "=== Backup saved to /backup/backup.sql ==="
    else
        echo "=== Database not ready, skipping backup ==="
    fi
}

shutdown() {
    backup
    kill -TERM "$CHILD_PID" 2>/dev/null
    wait "$CHILD_PID"
    exit $?
}

trap shutdown SIGTERM SIGINT

# Start postgres via the original entrypoint in background
docker-entrypoint.sh "$@" &
CHILD_PID=$!

# Wait for postgres process
wait "$CHILD_PID"
