#!/usr/bin/env bash
# Thin wrapper kept for deploy.sh, phase_snapshot.sh and the worker job: the backup itself is the Python engine `melorin.backup`
# (docs/designs/backup-restore-v1.md). Protocol is unchanged: progress on stderr, the artifact path as the LAST stdout line,
# exit 0 = ok, 3 = local backup complete but the off-site copy failed, anything else = failed.
#   MELORIN_BACKUP_KIND=scheduled|manual|pre-update|pre-restore   (default: scheduled)
set -euo pipefail
exec "${MELORIN_PYTHON:-python}" -m melorin.backup create --kind "${MELORIN_BACKUP_KIND:-scheduled}" "$@"
