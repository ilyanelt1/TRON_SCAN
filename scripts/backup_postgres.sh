#!/usr/bin/env bash
set -Eeuo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-compose.yaml}"
BACKUP_DIR="${BACKUP_DIR:-backups}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup_path="${1:-$BACKUP_DIR/tronscan-$timestamp.dump}"

if [[ -e "$backup_path" ]]; then
  printf 'Backup already exists: %s\n' "$backup_path" >&2
  exit 1
fi

mkdir -p -- "$(dirname -- "$backup_path")"
temporary_path="${backup_path}.tmp.$$"
trap 'rm -f -- "$temporary_path"' EXIT

docker compose -f "$COMPOSE_FILE" exec -T db \
  pg_dump --format=custom --no-owner --no-acl --username=tronscan --dbname=tronscan \
  > "$temporary_path"

if [[ ! -s "$temporary_path" ]]; then
  printf 'Backup command produced an empty file.\n' >&2
  exit 1
fi

docker compose -f "$COMPOSE_FILE" exec -T db pg_restore --list - \
  < "$temporary_path" > /dev/null

chmod 600 "$temporary_path"
mv -- "$temporary_path" "$backup_path"
trap - EXIT

printf 'Backup saved: %s\n' "$backup_path"
