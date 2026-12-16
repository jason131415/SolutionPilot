#!/bin/sh
# ============================================================
# SolutionPilot production DB backup (RC1 P0-09)
#
# Dumps the running compose PostgreSQL to a timestamped pg_dump custom-format
# file. The dump is created INSIDE the db container and streamed to the host,
# so no password ever appears on a command line or in a log.
#
# Usage (run from the repo root, with the production env exported or sourced):
#
#   export POSTGRES_USER=sp_beta POSTGRES_DB=solutionpilot
#   ./scripts/backup-db.sh
#
#   ENV_FILE=.env.production ./scripts/backup-db.sh
#   BACKUP_DIR=/var/backups/solutionpilot ./scripts/backup-db.sh
#
# Fail fast: any failure (stack down, pg_dump error, disk full) exits non-zero
# and prints to stderr — a backup that silently half-wrote is worse than none.
# ============================================================
set -euo pipefail

COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml"
ENV_FILE="${ENV_FILE:-.env.production}"
OUT_DIR="${BACKUP_DIR:-./backups}"
POSTGRES_USER="${POSTGRES_USER:?POSTGRES_USER is required — export it or source your production env file}"
POSTGRES_DB="${POSTGRES_DB:?POSTGRES_DB is required — export it or source your production env file}"

# The compose stack must be up — the dump runs through `docker compose exec`.
docker compose $COMPOSE_FILES --env-file "$ENV_FILE" ps --status running db >/dev/null 2>&1 \
  || { echo "error: db service is not running — start the stack first" >&2; exit 1; }

mkdir -p "$OUT_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$OUT_DIR/solutionpilot-$STAMP.dump"

docker compose $COMPOSE_FILES --env-file "$ENV_FILE" exec -T db \
  pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --format=custom --no-owner --no-privileges \
  > "$OUT"

echo "backup written: $OUT"
ls -lh "$OUT"
