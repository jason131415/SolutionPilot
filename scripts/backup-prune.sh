#!/bin/sh
# ============================================================
# SolutionPilot backup retention / prune (RC3-06)
#
# Deletes dumps older than BACKUP_RETENTION_DAYS (default 14) from BACKUP_DIR.
#
# SAFETY (fail closed):
#   - Only ever matches the exact pattern `solutionpilot-*.dump`.
#   - The systemd unit runs this ONLY after backup-db.sh AND backup-verify.sh
#     both succeeded (`&&` chain) — old backups are never deleted before a
#     fresh backup is proven to exist and be readable.
#   - Runs on the host with plain `find`; no secrets involved.
#
# Usage (repo root):
#   BACKUP_DIR=/var/backups/solutionpilot BACKUP_RETENTION_DAYS=14 \
#     ./scripts/backup-prune.sh
# ============================================================
set -euo pipefail

OUT_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

if [ ! -d "$OUT_DIR" ]; then
  echo "note: backup dir $OUT_DIR does not exist — nothing to prune"
  exit 0
fi

# Refuse absurd retention values (a typo like 0 would delete everything).
if [ "$RETENTION_DAYS" -lt 1 ] 2>/dev/null || [ "$RETENTION_DAYS" -gt 90 ]; then
  echo "error: BACKUP_RETENTION_DAYS out of range (1..90): $RETENTION_DAYS" >&2
  exit 1
fi

REMOVED="$(find "$OUT_DIR" -maxdepth 1 -type f -name 'solutionpilot-*.dump' \
  -mtime +"$RETENTION_DAYS" -print)"
if [ -n "$REMOVED" ]; then
  echo "pruning dumps older than ${RETENTION_DAYS} days:"
  printf '%s\n' "$REMOVED"
  find "$OUT_DIR" -maxdepth 1 -type f -name 'solutionpilot-*.dump' \
    -mtime +"$RETENTION_DAYS" -delete
else
  echo "no dumps older than ${RETENTION_DAYS} days to prune"
fi
