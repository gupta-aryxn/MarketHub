#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${CONTAINER_NAME:-markethub-postgres-prod}"
DB_NAME="${POSTGRES_DB:-markethub}"
DB_USER="${POSTGRES_USER:-postgres}"
BACKUP_DIR="${BACKUP_DIR:-$(dirname "$0")/../backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
VERIFY_RESTORE="${VERIFY_RESTORE:-false}"
ENVIRONMENT="${ENVIRONMENT:-production}"
BACKUP_AGE_RECIPIENT="${BACKUP_AGE_RECIPIENT:-}"
BACKUP_GPG_RECIPIENT="${BACKUP_GPG_RECIPIENT:-}"
ALLOW_UNENCRYPTED_BACKUP="${ALLOW_UNENCRYPTED_BACKUP:-false}"

if [ -z "$BACKUP_AGE_RECIPIENT" ] && [ -z "$BACKUP_GPG_RECIPIENT" ]; then
  if [ "$ENVIRONMENT" = "production" ] && [ "$ALLOW_UNENCRYPTED_BACKUP" != "true" ]; then
    echo "ERROR: BACKUP_AGE_RECIPIENT or BACKUP_GPG_RECIPIENT is required in production (or set ALLOW_UNENCRYPTED_BACKUP=true for local testing)." >&2
    exit 1
  fi
fi

mkdir -p "$BACKUP_DIR"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
RAW_BACKUP_FILE="${BACKUP_DIR}/markethub_${TIMESTAMP}.dump"
trap 'rm -f "$RAW_BACKUP_FILE"' EXIT

echo "Creating PostgreSQL custom-format backup: ${RAW_BACKUP_FILE}"
docker exec "$CONTAINER_NAME" pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc -f "/tmp/markethub_${TIMESTAMP}.dump"
docker cp "${CONTAINER_NAME}:/tmp/markethub_${TIMESTAMP}.dump" "$RAW_BACKUP_FILE"
docker exec "$CONTAINER_NAME" rm -f "/tmp/markethub_${TIMESTAMP}.dump"

if [ ! -s "$RAW_BACKUP_FILE" ]; then
  echo "ERROR: Backup file is missing or empty: ${RAW_BACKUP_FILE}" >&2
  exit 1
fi

if [ "$VERIFY_RESTORE" = "true" ]; then
  VERIFY_DB="${DB_NAME}_verify_${TIMESTAMP}"
  echo "Verifying restore integrity into temporary DB: ${VERIFY_DB}"
  docker exec "$CONTAINER_NAME" createdb -U "$DB_USER" "$VERIFY_DB"
  trap 'rm -f "$RAW_BACKUP_FILE"; docker exec "$CONTAINER_NAME" rm -f /tmp/verify.dump || true; docker exec "$CONTAINER_NAME" dropdb -U "$DB_USER" --if-exists "$VERIFY_DB" || true' EXIT
  docker cp "$RAW_BACKUP_FILE" "${CONTAINER_NAME}:/tmp/verify.dump"
  docker exec "$CONTAINER_NAME" pg_restore -U "$DB_USER" -d "$VERIFY_DB" --no-owner --no-acl /tmp/verify.dump
  TABLE_COUNT=$(docker exec "$CONTAINER_NAME" psql -U "$DB_USER" -d "$VERIFY_DB" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")
  echo "Restore verification succeeded. Public tables restored: ${TABLE_COUNT}"
fi

FINAL_BACKUP_FILE="$RAW_BACKUP_FILE"
if [ -n "$BACKUP_AGE_RECIPIENT" ]; then
  FINAL_BACKUP_FILE="${RAW_BACKUP_FILE}.age"
  age -r "$BACKUP_AGE_RECIPIENT" -o "$FINAL_BACKUP_FILE" "$RAW_BACKUP_FILE"
  rm -f "$RAW_BACKUP_FILE"
elif [ -n "$BACKUP_GPG_RECIPIENT" ]; then
  FINAL_BACKUP_FILE="${RAW_BACKUP_FILE}.gpg"
  gpg --batch --yes --trust-model always --encrypt --recipient "$BACKUP_GPG_RECIPIENT" --output "$FINAL_BACKUP_FILE" "$RAW_BACKUP_FILE"
  rm -f "$RAW_BACKUP_FILE"
else
  # Local/dev explicit unencrypted mode; prevent EXIT trap from deleting it
  trap - EXIT
fi

find "$BACKUP_DIR" \( -name "markethub_*.dump" -o -name "markethub_*.dump.age" -o -name "markethub_*.dump.gpg" \) -type f -mtime +"$RETENTION_DAYS" -delete
echo "Backup completed successfully: ${FINAL_BACKUP_FILE}"
