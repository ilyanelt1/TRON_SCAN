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

docker compose -f "$COMPOSE_FILE" exec -T db pg_isready -U tronscan -d tronscan \
  > /dev/null
docker compose -f "$COMPOSE_FILE" exec -T db pg_restore --list - \
  < "$backup_path" > /dev/null

if [[ "$confirm" -ne 1 ]]; then
  printf 'WARNING: this will replace database objects in the TRON_SCAN database.\n'
  read -r -p 'Type RESTORE to continue: ' answer
  if [[ "$answer" != "RESTORE" ]]; then
    printf 'Restore cancelled.\n'
    exit 1
  fi
fi

services_stopped=0
restart_services() {
  if [[ "$services_stopped" -eq 1 ]]; then
    docker compose -f "$COMPOSE_FILE" start api worker > /dev/null || true
  fi
}
trap restart_services EXIT

services_stopped=1
docker compose -f "$COMPOSE_FILE" stop api worker

docker compose -f "$COMPOSE_FILE" exec -T db \
  pg_restore --single-transaction --clean --if-exists --no-owner --no-acl \
  --username=tronscan --dbname=tronscan - < "$backup_path"

docker compose -f "$COMPOSE_FILE" start api worker
services_stopped=0
trap - EXIT

printf 'Database restored from: %s\n' "$backup_path"
