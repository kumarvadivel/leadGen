#!/bin/bash
if [ -f /backup/backup.sql ]; then
    echo "Found backup.sql — restoring data..."
    psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" < /backup/backup.sql
    echo "Backup restored successfully."
else
    echo "No backup.sql found — starting fresh."
fi
