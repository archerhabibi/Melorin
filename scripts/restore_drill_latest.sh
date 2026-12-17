#!/usr/bin/env bash
# Restore drill against the NEWEST encrypted backup (audit P0-5 / T5): proves the backups can actually be restored.
# Run it on a machine that is NOT the production host - the age identity (private key) must live off the server.
#
#   BACKUP_SOURCE=<dir | rclone-remote:path>  BACKUP_IDENTITY_FILE=<age identity>  MELORIN_DATABASE_URL=<scratch postgres url> \
#     scripts/restore_drill_latest.sh
#
# * picks the newest melorin-*.mbk.age (+ .sha256 + .meta.json) from a directory, or downloads it with rclone for a remote source
# * fails when the newest backup is older than MELORIN_RPO_HOURS (default 24) - a silently stopped backup is caught here
# * restores into a uniquely named temporary database and drops it afterwards, comparing every row count with the manifest
# * appends one result line to $RESTORE_DRILL_LOG (default var/restore-drill.log); exit 0 only when everything passed
# Needs the Python engine: run from a checkout with `pip install -r apps/api/requirements.txt` (or inside the api image).
set -euo pipefail
: "${BACKUP_SOURCE:?BACKUP_SOURCE is required (directory or rclone remote:path)}"
: "${BACKUP_IDENTITY_FILE:?BACKUP_IDENTITY_FILE is required}"
: "${MELORIN_DATABASE_URL:?MELORIN_DATABASE_URL (scratch PostgreSQL with CREATEDB rights) is required}"
: "${MELORIN_RPO_HOURS:=24}"
: "${RESTORE_DRILL_LOG:=var/restore-drill.log}"
HERE="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
mkdir -p "$(dirname "$RESTORE_DRILL_LOG")"
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$RESTORE_DRILL_LOG"; }
die() { log "RESTORE DRILL FAILED: $*"; exit 1; }

if [ -d "$BACKUP_SOURCE" ]; then
  newest="$(find "$BACKUP_SOURCE" -maxdepth 1 -type f -name 'melorin-*.mbk.age' | sort | tail -n1)"
  [ -n "$newest" ] || die "no melorin-*.mbk.age in $BACKUP_SOURCE"
  name="$(basename "$newest")"
  cp "$newest" "$work/" && cp "$newest.meta.json" "$newest.sha256" "$work/" 2>/dev/null || die "metadata/checksum files missing next to $newest"
else
  command -v rclone >/dev/null || die "rclone is required for remote sources"
  name="$(rclone lsf --files-only "$BACKUP_SOURCE" | grep -E '^melorin-.*\.mbk\.age$' | sort | tail -n1 || true)"
  [ -n "$name" ] || die "no melorin-*.mbk.age at $BACKUP_SOURCE"
  for f in "$name" "$name.sha256" "$name.meta.json"; do rclone copyto "$BACKUP_SOURCE/$f" "$work/$f" || die "download of $f failed"; done
fi

export MELORIN_BACKUP_DIR="$work" PYTHONPATH="$HERE/../apps/api${PYTHONPATH:+:$PYTHONPATH}"
out="$("${MELORIN_PYTHON:-python3}" -m melorin.backup verify "$name" --identity "$BACKUP_IDENTITY_FILE" --drill --max-age-hours "$MELORIN_RPO_HOURS" 2>&1)" \
  || { printf '%s\n' "$out" | tail -n 20 >&2; die "restore of $name failed: $(printf '%s' "$out" | tail -n1)"; }
log "RESTORE DRILL OK: $name $(printf '%s' "$out" | tail -n1)"
