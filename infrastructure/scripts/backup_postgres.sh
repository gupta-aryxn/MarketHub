#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${CONTAINER_NAME:-markethub-postgres-prod}"
DB_NAME="${POSTGRES_DB:-markethub}"
DB_USER="${POSTGRES_USER:-postgres}"
BACKUP_DIR="${BACKUP_DIR:-$(dirname "$0")/../backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
VERIFY_RESTORE="${VERIFY_RESTORE:-false}"

mkdir -p "$BACKUP_DIR"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_FILE="${BACKUP_DIR}/markethub_${TIMESTAMP}.dump"

echo "Creating PostgreSQL custom-format backup: ${BACKUP_FILE}"
docker exec "$CONTAINER_NAME" pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc -f "/tmp/markethub_${TIMESTAMP}.dump"
docker cp "${CONTAINER_NAME}:/tmp/markethub_${TIMESTAMP}.dump" "$BACKUP_FILE"
docker exec "$CONTAINER_NAME" rm -f "/tmp/markethub_${TIMESTAMP}.dump"

if [ ! -s "$BACKUP_FILE" ]; then
  echo "ERROR: Backup file is missing or empty: ${BACKUP_FILE}" >&2
  exit 1
fi

if [ "$VERIFY_RESTORE" = "true" ]; then
  VERIFY_DB="${DB_NAME}_verify_${TIMESTAMP}"
  echo "Verifying restore integrity into temporary DB: ${VERIFY_DB}"
  docker exec "$CONTAINER_NAME" createdb -U "$DB_USER" "$VERIFY_DB"
  trap 'docker exec "$CONTAINER_NAME" rm -f /tmp/verify.dump || true; docker exec "$CONTAINER_NAME" dropdb -U "$DB_USER" --if-exists "$VERIFY_DB" || true' EXIT
  docker cp "$BACKUP_FILE" "${CONTAINER_NAME}:/tmp/verify.dump"
  docker exec "$CONTAINER_NAME" pg_restore -U "$DB_USER" -d "$VERIFY_DB" --no-owner --no-acl /tmp/verify.dump
  TABLE_COUNT=$(docker exec "$CONTAINER_NAME" psql -U "$DB_USER" -d "$VERIFY_DB" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")
  echo "Restore verification succeeded. Public tables restored: ${TABLE_COUNT}"
fi

find "$BACKUP_DIR" -name "markethub_*.dump" -type f -mtime +"$RETENTION_DAYS" -delete
echo "Backup completed successfully."
