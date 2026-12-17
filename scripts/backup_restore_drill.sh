#!/usr/bin/env bash
# I41 restore drill: restore ONE bundle into a uniquely named throw-away database, compare every table's row count with the
# manifest, drop the database. Destructive only to that temporary database (melorin.backup.restore.drill).
#   BACKUP_ARCHIVE=<melorin-*.mbk.age>  BACKUP_IDENTITY_FILE=<age identity>  MELORIN_DATABASE_URL=<postgres url with CREATEDB rights>
set -euo pipefail
: "${BACKUP_ARCHIVE:?BACKUP_ARCHIVE is required}"
: "${BACKUP_IDENTITY_FILE:?BACKUP_IDENTITY_FILE is required}"
: "${MELORIN_DATABASE_URL:?MELORIN_DATABASE_URL is required}"
MELORIN_BACKUP_DIR="$(dirname "$BACKUP_ARCHIVE")"
export MELORIN_BACKUP_DIR
"${MELORIN_PYTHON:-python}" -m melorin.backup verify "$(basename "$BACKUP_ARCHIVE")" --identity "$BACKUP_IDENTITY_FILE" --drill
