#!/usr/bin/env bash
# The backup signing key (design D10). Shared by install_server.sh, the offline shell test and the real-stack restore test, so that
# the thing the tests run is the thing an installation runs.

BK_CONTAINER_UID=10001 # apps/api/Dockerfile: `useradd --uid 10001 appuser`

# bk_ensure_signing_key DIR (= secrets/backup)
# Makes DIR/signing-key.pem when missing and puts its PUBLIC half on DIR/age-identity.txt (when that file is on this host) as a comment
# line, which age ignores. Lines of earlier keys are KEPT: the backups they signed stay restorable.
# Sets BK_IDENTITY_CHANGED=1 when the identity file got a new line (the operator's off-server copy is then out of date).
bk_ensure_signing_key() {
  local key="$1/signing-key.pem" id="$1/age-identity.txt" pub line
  # `docker compose run/up` without the file puts an empty DIRECTORY at the mount source, and `-s` calls a directory non-empty
  if [ -d "$key" ]; then rmdir "$key" || return 1; fi
  if [ ! -s "$key" ]; then
    openssl genpkey -algorithm ed25519 -out "$key" 2>/dev/null || return 1
  fi
  # the backup container runs as an unprivileged user with every capability dropped: it must OWN the file to be able to read it
  chown "$BK_CONTAINER_UID:$BK_CONTAINER_UID" "$key" && chmod 400 "$key" || return 1
  [ -s "$id" ] || return 0
  pub="$(openssl pkey -in "$key" -pubout -outform DER 2>/dev/null | tail -c 32 | base64 | tr -d '\n')"
  [ "${#pub}" = 44 ] || return 1
  line="# melorin-backup-verify-key: $pub"
  grep -qxF -- "$line" "$id" && return 0
  # never glue the comment onto the private key line of a file that lost its final newline
  [ -z "$(tail -c1 "$id")" ] || printf '\n' >>"$id" || return 1
  printf '%s\n' "$line" >>"$id" || return 1
  # shellcheck disable=SC2034  # read by the callers
  BK_IDENTITY_CHANGED=1
}
