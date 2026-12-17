#!/usr/bin/env bash
# F008 restore evidence gate, now on the bundle format: checksum + age decrypt + manifest + every component hash + pg_restore --list.
#   BACKUP_ARCHIVE=<path to melorin-*.mbk.age>  BACKUP_IDENTITY_FILE=<age identity>  scripts/backup_restore_verify.sh
set -euo pipefail
: "${BACKUP_ARCHIVE:?BACKUP_ARCHIVE is required}"
: "${BACKUP_IDENTITY_FILE:?BACKUP_IDENTITY_FILE is required}"
MELORIN_BACKUP_DIR="$(dirname "$BACKUP_ARCHIVE")"
export MELORIN_BACKUP_DIR
"${MELORIN_PYTHON:-python}" -m melorin.backup verify "$(basename "$BACKUP_ARCHIVE")" --identity "$BACKUP_IDENTITY_FILE"
echo "restore archive verification passed: $BACKUP_ARCHIVE"
