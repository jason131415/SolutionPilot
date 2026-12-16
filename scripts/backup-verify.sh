#!/bin/sh
# ============================================================
# SolutionPilot backup verification (RC3-06)
#
# Verifies the NEWEST backup in BACKUP_DIR:
#   1. a backup file exists
#   2. it is non-zero bytes
#   3. `pg_restore --list` can read the archive (run inside the db
#      container, so the host does not need a PostgreSQL client)
#
# Intended to run right after backup-db.sh (the systemd unit chains
# `backup-db.sh && backup-verify.sh && backup-prune.sh`), so retention NEVER
# deletes old backups before a fresh one is proven good — fail closed.
#
# Usage (repo root):
#   ENV_FILE=.env.production BACKUP_DIR=/var/backups/solutionpilot \
#     POSTGRES_USER=sp_beta POSTGRES_DB=solutionpilot ./scripts/backup-verify.sh
# ============================================================
set -euo pipefail

COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml"
ENV_FILE="${ENV_FILE:-.env.production}"
OUT_DIR="${BACKUP_DIR:-./backups}"
POSTGRES_USER="${POSTGRES_USER:?POSTGRES_USER is required — export it or source your production env file}"
POSTGRES_DB="${POSTGRES_DB:?POSTGRES_DB is required — export it or source your production env file}"

LATEST="$(ls -1t "$OUT_DIR"/solutionpilot-*.dump 2>/dev/null | head -n 1 || true)"
if [ -z "$LATEST" ]; then
  echo "error: no solutionpilot-*.dump found in $OUT_DIR" >&2
  exit 1
fi

if [ ! -f "$LATEST" ]; then
  echo "error: backup path is not a file: $LATEST" >&2
  exit 1
fi

if [ ! -s "$LATEST" ]; then
  echo "error: backup is 0 bytes: $LATEST" >&2
  exit 1
fi

# pg_restore --list only reads the archive (no DB connection needed), but we
# run it in the db container so the host needs no PostgreSQL client binaries.
if ! docker compose $COMPOSE_FILES --env-file "$ENV_FILE" exec -T db \
     pg_restore --list < "$LATEST" >/dev/null 2>&1; then
  echo "error: pg_restore --list failed for $LATEST — archive unreadable/corrupt" >&2
  exit 1
fi

echo "verified: $LATEST ($(du -h "$LATEST" 2>/dev/null | cut -f1), pg_restore --list OK)"
