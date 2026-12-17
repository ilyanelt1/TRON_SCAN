#!/usr/bin/env bash
set -Eeuo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-compose.yaml}"
confirm=0

if [[ "${1:-}" == "--yes" ]]; then
  confirm=1
  shift
fi

if [[ "$#" -ne 1 ]]; then
  printf 'Usage: %s [--yes] PATH_TO_BACKUP.dump\n' "$0" >&2
  exit 2
fi

backup_path="$1"
if [[ ! -f "$backup_path" || ! -s "$backup_path" ]]; then
  printf 'Backup file does not exist or is empty: %s\n' "$backup_path" >&2
  exit 1
fi

container_backup_path="/tmp/tronscan-restore-$$.dump"
services_stopped=0

cleanup() {
  docker compose -f "$COMPOSE_FILE" exec -T db rm -f "$container_backup_path" \
    > /dev/null 2>&1 || true
  if [[ "$services_stopped" -eq 1 ]]; then
    docker compose -f "$COMPOSE_FILE" start api worker > /dev/null || true
  fi
}
trap cleanup EXIT

docker compose -f "$COMPOSE_FILE" exec -T db pg_isready -U tronscan -d tronscan \
  > /dev/null
docker compose -f "$COMPOSE_FILE" exec -T db \
  sh -c "umask 077; cat > '$container_backup_path'" < "$backup_path"
docker compose -f "$COMPOSE_FILE" exec -T db \
  pg_restore --list "$container_backup_path" > /dev/null

if [[ "$confirm" -ne 1 ]]; then
  printf 'WARNING: this will replace database objects in the TRON_SCAN database.\n'
  read -r -p 'Type RESTORE to continue: ' answer
  if [[ "$answer" != "RESTORE" ]]; then
    printf 'Restore cancelled.\n'
    exit 1
  fi
fi

services_stopped=1
docker compose -f "$COMPOSE_FILE" stop api worker

docker compose -f "$COMPOSE_FILE" exec -T db \
  pg_restore --single-transaction --clean --if-exists --no-owner --no-acl \
  --username=tronscan --dbname=tronscan "$container_backup_path"

docker compose -f "$COMPOSE_FILE" start api worker
services_stopped=0
cleanup
trap - EXIT

printf 'Database restored from: %s\n' "$backup_path"
