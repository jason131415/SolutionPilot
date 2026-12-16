#!/bin/sh
# ============================================================
# SolutionPilot production DB restore (RC1 P0-09)
#
# Restores a pg_dump custom-format backup. By DEFAULT it restores into a NEW
# database and NEVER touches the live database. Overwriting the live database
# requires BOTH an explicit flag and a typed confirmation — there is no way to
# clobber production data by accident.
#
# Usage (run from the repo root):
#
#   # 1) Restore into a NEW database first (recommended, zero risk):
#   export POSTGRES_USER=sp_beta
#   RESTORE_TARGET_DB=solutionpilot_restored ./scripts/restore-db.sh ./backups/solutionpilot-20260917-120000.dump
#
#   # 2) Verify the data, then promote the new database if satisfied:
#   docker compose -f docker-compose.yml -f docker-compose.prod.yml \
#       --env-file .env.production exec db psql -U sp_beta -d solutionpilot_restored -c '\dt'
#
#   # 3) ONLY for a deliberate replace of the live DB (dangerous):
#   ALLOW_REPLACE=1 ./scripts/restore-db.sh ./backups/solutionpilot-20260917-120000.dump
#   #    -> the script will ask you to type YES
#
# Fail fast: missing backup file, live-DB target without ALLOW_REPLACE, a
# failed createdb/pg_restore — all exit non-zero with a clear message.
# ============================================================
set -euo pipefail

DUMP="${1:?usage: restore-db.sh <backup.dump> [RESTORE_TARGET_DB=name]}"
[ -f "$DUMP" ] || { echo "error: backup file not found: $DUMP" >&2; exit 1; }

COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml"
ENV_FILE="${ENV_FILE:-.env.production}"
POSTGRES_USER="${POSTGRES_USER:?POSTGRES_USER is required — export it or source your production env file}"
POSTGRES_DB="${POSTGRES_DB:?POSTGRES_DB is required — export it or source your production env file}"
TARGET_DB="${RESTORE_TARGET_DB:-$POSTGRES_DB}"

docker compose $COMPOSE_FILES --env-file "$ENV_FILE" ps --status running db >/dev/null 2>&1 \
  || { echo "error: db service is not running — start the stack first" >&2; exit 1; }

if [ "$TARGET_DB" = "$POSTGRES_DB" ]; then
  if [ "${ALLOW_REPLACE:-0}" != "1" ]; then
    echo "REFUSING to restore into the live database '$TARGET_DB'." >&2
    echo "Restore into a NEW database first, verify, then decide:" >&2
    echo "  RESTORE_TARGET_DB=solutionpilot_restored $0 $DUMP" >&2
    exit 1
  fi
  echo "DANGER: this will DROP and recreate the live database '$TARGET_DB'." >&2
  printf 'Type YES to continue: ' >&2
  read -r answer
  [ "$answer" = "YES" ] || { echo "aborted." >&2; exit 1; }
  docker compose $COMPOSE_FILES --env-file "$ENV_FILE" exec -T db \
    dropdb --if-exists -U "$POSTGRES_USER" "$TARGET_DB"
fi

# Create the target database if it does not exist. createdb fails if it DOES
# exist (unless ALLOW_REPLACE already dropped it) — restoring over an existing
# database is never silent.
docker compose $COMPOSE_FILES --env-file "$ENV_FILE" exec -T db \
  createdb -U "$POSTGRES_USER" "$TARGET_DB" 2>/dev/null \
  || { echo "error: database '$TARGET_DB' already exists — restore into a new name (RESTORE_TARGET_DB) or set ALLOW_REPLACE=1 deliberately" >&2; exit 1; }

# Stream the dump file into the db container and restore. pg_restore reads the
# archive from stdin only when NO filename argument is given (unlike pg_dump,
# "-" is treated as a literal file named "-"). --no-owner keeps the schema
# owned by the configured user; restore errors (set -e) fail the script.
docker compose $COMPOSE_FILES --env-file "$ENV_FILE" exec -T db \
  pg_restore -U "$POSTGRES_USER" -d "$TARGET_DB" --no-owner --no-privileges < "$DUMP"

echo "restore complete: $DUMP -> database '$TARGET_DB'"
