#!/bin/bash
# Daily pg_dump of the warehouse database (optional "ops" profile).
#
#   backup.sh          loop forever: dump once a day at BACKUP_HOUR_UTC
#   backup.sh once     dump now, prune, exit (manual run)
#
# Dumps are custom-format (pg_dump -Fc, compressed, restorable with pg_restore)
# and written to /backups as warehouse_<UTC timestamp>.dump. Only the newest
# BACKUP_RETENTION dumps are kept. Credentials come from PGUSER/PGPASSWORD,
# which docker-compose fills from .env.
set -euo pipefail

BACKUP_DIR=/backups
RETENTION="${BACKUP_RETENTION:-7}"
HOUR="${BACKUP_HOUR_UTC:-2}"
export PGHOST="${PGHOST:-postgres}" PGDATABASE="${PGDATABASE:-warehouse}"

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) backup: $*"; }

dump_once() {
  local ts out
  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  out="${BACKUP_DIR}/${PGDATABASE}_${ts}.dump"
  log "starting pg_dump of ${PGDATABASE} on ${PGHOST} -> ${out}"
  # Write to a temp name and rename, so a failed or partial dump is never
  # counted as one of the kept backups.
  if pg_dump --format=custom --compress=6 --no-password --file="${out}.partial"; then
    mv "${out}.partial" "${out}"
    log "done: $(du -h "${out}" | cut -f1) ${out}"
  else
    rm -f "${out}.partial"
    log "FAILED: pg_dump exited non-zero"
    return 1
  fi
  # Retention: keep the newest $RETENTION dumps (timestamped names sort by time).
  ls -1 "${BACKUP_DIR}/${PGDATABASE}"_*.dump 2>/dev/null | sort -r | tail -n +"$((RETENTION + 1))" \
    | while read -r old; do log "pruning ${old}"; rm -f -- "${old}"; done
  log "kept: $(ls -1 "${BACKUP_DIR}/${PGDATABASE}"_*.dump | wc -l) of max ${RETENTION}"
}

seconds_until_next_run() {
  local now next
  now=$(date -u +%s)
  next=$(date -u -d "today ${HOUR}:00" +%s)
  [ "${next}" -le "${now}" ] && next=$(date -u -d "tomorrow ${HOUR}:00" +%s)
  echo $((next - now))
}

mkdir -p "${BACKUP_DIR}"
# bash as PID 1 ignores SIGTERM by default; exit cleanly on docker stop.
trap 'log "stopping"; exit 0' TERM INT

if [ "${1:-}" = "once" ]; then
  dump_once
  exit $?
fi

log "scheduler started: daily at ${HOUR}:00 UTC, keeping ${RETENTION} dumps"
while true; do
  wait_s=$(seconds_until_next_run)
  log "next run in ${wait_s}s"
  sleep "${wait_s}" & wait $!
  dump_once || log "will retry at the next scheduled run"
done
