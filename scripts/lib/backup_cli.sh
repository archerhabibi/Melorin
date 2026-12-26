#!/usr/bin/env bash
# shellcheck disable=SC2034  # UI_CANCELLED is read by ui_result in lib/ui.sh
# `melorin backup ...` and `melorin restore ...` (sourced by melorin.sh; docs/designs/backup-restore-v1.md).
# All real work is done by the Python engine `python -m melorin.backup` inside a one-off container of the `backup` service (it has the
# pg clients, age, the volumes and the network). This file only orchestrates the HOST side: which services to stop, handing over the
# age identity, the .env updates the engine asks for, the health check afterwards, and the way back when anything fails.
# The identity and a --from file reach the container on STDIN, never as bind mounts: on the host they are root:root 0600, while the
# container runs as an unprivileged user that could not read them.
# Needs from the caller: compose, env_get, env_set, installed, info, ok, warn, err, pause, APP_DIR (ASSUME_YES / NONINTERACTIVE optional).

BK_INCOMING=/app/var/backups/.incoming.part
BK_WRITERS=(api worker telegram_main telegram_reseller backup)
# the ones that act on their own (send messages, settle payments, take backups): after a restore they must not touch the data before it proved healthy
BK_JOBS=(worker telegram_main telegram_reseller backup)

bk_engine() { compose run -T --rm --no-deps backup python -m melorin.backup "$@" </dev/null; }
bk_engine_id() { local idf="$1"; shift; compose run -T --rm --no-deps backup python -m melorin.backup "$@" --identity - <"$idf"; }

# melorin.sh moves into the install folder before anything runs, so a relative path the operator types ("--from x.mbk.age",
# "backup download NAME .") would be looked for THERE instead of where they stand. bk_path gives it back in absolute form.
# shellcheck disable=SC2088  # the quoted "~" patterns match a tilde the operator typed at a prompt, which the shell has not expanded
bk_path() { # bk_path PATH -> absolute path (a relative one is taken from the folder melorin was started in); nothing for an empty PATH
  case "${1:-}" in
    "") return 0 ;;
    /*) printf '%s\n' "$1" ;;
    "~"|"~/"*) printf '%s\n' "${HOME:-/root}${1#"~"}" ;;
    *) printf '%s\n' "${ORIG_PWD:-$PWD}/$1" ;;
  esac
}

# A typed answer at a prompt of these libraries. Ctrl-C (status > 128) or end of input (1) gives up, and UI_CANCELLED keeps the menu
# from calling that a failure. posix mode only around the read: with the INT trap of melorin.sh a plain `read` would just start again.
bk_ask() { # bk_ask PROMPT VARIABLE
  local bk_rc=0
  set -o posix
  read -r -p "$1" "$2" || bk_rc=$?
  set +o posix
  [ "$bk_rc" = 0 ] || { echo; UI_CANCELLED=1; }
  return "$bk_rc"
}
bk_identity() { # bk_identity [FILE] -> prints the identity file path to use, or fails with an explanation
  local f
  if [ -n "${1:-}" ]; then f="$(bk_path "$1")"; else f="$APP_DIR/secrets/backup/age-identity.txt"; fi
  if [ ! -s "$f" ]; then
    err "The age identity (private key) file was not found: $f"
    err "  It decrypts backups, so a careful operator keeps it OFF this server. Pass your copy with: --identity /path/to/age-identity.txt"
    return 1
  fi
  readlink -f "$f"
}

bk_json_get() { # bk_json_get KEY < pretty-printed json -> first scalar value of KEY
  sed -n "s/^ *\"$1\": \"\{0,1\}\([^\",]*\)\"\{0,1\},\{0,1\}\$/\1/p" | head -n1
}

bk_writers_stop() {
  info "Stopping the services that write data (${BK_WRITERS[*]})..."
  compose stop "${BK_WRITERS[@]}" >/dev/null 2>&1 || { err "Could not stop the services; nothing was changed."; return 1; }
}
bk_writers_start() { bk_up_all --remove-orphans >/dev/null 2>&1; }   # a paused system stays paused (lib/backup_pause.sh)

# After a restore the data is not trusted yet: bring up everything EXCEPT the job services first (a worker that wakes up on restored data can
# send a message or settle a refund a second time), check health, and only then start the jobs.
bk_front_start() {
  local svc front=()
  mapfile -t front < <(bk_front_services)
  [ "${#front[@]}" -gt 0 ] || return 1
  # Not silenced: when a start fails (an unhealthy sidecar such as alertmanager is enough, the api waits for it) the restore is rolled back,
  # and the operator must be able to see why instead of only "did not become healthy".
  local out
  out="$(compose up -d --remove-orphans "${front[@]}" 2>&1)" && return 0
  warn "Starting the services failed; the last lines of docker compose:"
  printf '%s\n' "$out" | tail -n 8 | while IFS= read -r svc; do warn "  $svc"; done
  return 1
}
bk_jobs_start() { compose up -d --remove-orphans "${BK_JOBS[@]}" >/dev/null 2>&1; }

# The only .env changes a restore may ask for, and what their values may look like (the engine checks the same; this is the last line of
# defence, because this script is what finally writes the file). Anything else is refused, not cleaned.
bk_env_update_ok() { # bk_env_update_ok KEY VALUE
  local tok='[A-Za-z0-9_+/=.~-]+'
  case "$1" in
    MELORIN_JWT_SECRET) [[ "$2" =~ ^${tok}$ ]] && [ "${#2}" -le 512 ] ;;
    MELORIN_ENCRYPTION_KEY_PREVIOUS) [[ "$2" =~ ^${tok}(,${tok})*$ ]] && [ "${#2}" -le 4096 ] ;;
    MELORIN_DOMAIN|MELORIN_ADMIN_DOMAIN) valid_domain "$2" ;;   # the backup's domains, when --domain backup was chosen (lib/backup_domains.sh)
    *) return 1 ;;
  esac
}

# var/env.before-restore is a full copy of .env (JWT secret, database password, encryption keys, bot tokens). It exists only while the restore
# can still be undone: made right before .env is first changed, removed when the restore is accepted or undone.
bk_keep_env_copy() { [ -f var/env.before-restore ] || ( umask 077; mkdir -p var; cp -p .env var/env.before-restore ); }
bk_drop_env_copy() { rm -f var/env.before-restore; }

bk_ready() { # exit 0 when the API reports ready
  compose exec -T api python - >/dev/null 2>&1 <<'PY'
import os, urllib.error, urllib.request
req = urllib.request.Request("http://127.0.0.1:8000/health/ready", headers={"X-Melorin-Health-Token": os.environ.get("MELORIN_HEALTH_TOKEN", "")})
try:
    code = urllib.request.urlopen(req, timeout=8).status
except urllib.error.HTTPError as e:
    code = e.code
except Exception:
    code = 0
raise SystemExit(0 if code == 200 else 1)
PY
}

# /health/ready also demands a fresh worker heartbeat, and the worker is exactly what a restore keeps down until the data is verified, so
# right after the swap that check can never pass. Before the jobs start we ask only what can be true then: PostgreSQL answers, Redis answers.
bk_ready_core() { # exit 0 when the API container can reach PostgreSQL and Redis
  compose exec -T api python - >/dev/null 2>&1 <<'PY'
import asyncio, sys
from melorin.core.health import probe_database, probe_worker

async def main() -> int:
    db = await probe_database()
    redis = await probe_worker()
    return 0 if db.ok and redis.redis_ok else 1

sys.exit(asyncio.run(main()))
PY
}

bk_wait_core_ready() { # bk_wait_core_ready SECONDS
  local deadline=$((SECONDS + ${1:-150}))
  while [ "$SECONDS" -lt "$deadline" ]; do bk_ready_core && return 0; sleep "${BK_POLL:-5}"; done
  return 1
}

bk_wait_ready() { # bk_wait_ready SECONDS  (the full /health/ready: needs the worker's heartbeat)
  local deadline=$((SECONDS + ${1:-150}))
  while [ "$SECONDS" -lt "$deadline" ]; do bk_ready && return 0; sleep "${BK_POLL:-5}"; done
  return 1
}

usage_backup() {
  cat <<'HELP'
melorin backup [now|list|verify|prune|pin|unpin|download|key]
  melorin backup [now] [note]        make a complete encrypted backup now (database + uploads + encryption key)
  melorin backup list                list backups (newest first)
  melorin backup verify [NAME] [--deep] [--drill] [--identity FILE]
                                     checksum; --deep also decrypts and checks every file; --drill also restores into a scratch database
  melorin backup prune [--dry-run]   apply the retention policy now
  melorin backup pin|unpin NAME      protect / release a backup from automatic deletion
  melorin backup download NAME [DIR] copy a backup file out of the server (keep one OFF this server!)
  melorin backup key [show|saved|remove]
                                     where the decryption key is, how to copy it off this server, confirm the copy (saved), show it on screen, or take it off the server
melorin restore [NAME|latest] [--from FILE] [--identity FILE] [--yes] [--no-safety-backup] [--allow-key-mismatch] [--keep-previous]
               [--domain keep|backup] [--skip-dns-check] [--start-paused]
                                     --domain: when the backup was made on a server with other domains, keep THIS server's (default, never
                                     asks when --yes) or take the backup's (only if they point here; --skip-dns-check waives that when a
                                     CDN or proxy sits in front). Equal domains: nothing is asked.
                                     --start-paused: bring the panel up but keep the Telegram bots and the background jobs down until
                                     'melorin resume' (use it when the old server may still be running: two pollers on one bot token
                                     make Telegram answer 409). The restore stays pending meanwhile, so it can still be undone.
melorin restore --status | --commit | --rollback
melorin resume [--yes] [--keep-previous]   start the bots and jobs after --start-paused
melorin export                     on the OLD server: one encrypted file with everything, for a new server
melorin move [FILE.kit|root@OLD]   on the NEW server: bring it over (installs first when needed)
HELP
}

bk_list() { # a row is ~100 columns: on a narrower terminal the details go under the name. A pipe gets the engine's own lines.
  local cols=""
  [ ! -t 1 ] || read -r _ cols < <(stty size 2>/dev/null) || true
  if ! [[ "$cols" =~ ^[1-9][0-9]*$ ]] || [ "$cols" -ge 100 ]; then bk_engine list; return; fi
  bk_engine list | awk -v w="$cols" '
    $1 ~ /^melorin-.*\.mbk\.age$/ && NF >= 7 {
      print $1
      head = "    " $2 " " $3 "  " $4 "  " $5 " " $6
      tail = $7
      for (i = 8; i <= NF; i++) tail = tail " " $i
      if (length(head) + 2 + length(tail) < w) print head "  " tail; else { print head; print "    " tail }
      next
    }
    { print }'
}

do_backup() {
  installed || { err "Not installed yet."; return 1; }
  local sub="${1:-now}"; [ $# -gt 0 ] && shift
  case "$sub" in
    now) info "Creating a backup (this can take a while for a big database)..."; bk_backup_now manual "$*" && bk_key_reminder ;;
    list) bk_list ;;
    prune) bk_engine prune "$@" ;;
    pin|unpin) [ $# -ge 1 ] || { err "usage: melorin backup $sub NAME"; return 2; }; bk_engine "$sub" "$1" ;;
    verify) bk_verify "$@" ;;
    download) bk_download "$@" ;;
    key) bk_key "$@" ;;
    help|-h|--help) usage_backup ;;
    *) usage_backup >&2; return 2 ;;
  esac
}

# Through the application (not the bare engine) so the run shows in the panel's history and goes off-site like a scheduled one.
bk_backup_now() { # bk_backup_now KIND [NOTE]
  local args=(--kind "$1")
  [ -n "${2:-}" ] && args+=(--note "$2")
  compose run -T --rm --no-deps backup python -m melorin.worker.backup_run "${args[@]}" </dev/null
}

bk_verify() {
  local name="latest" deep=0 drill=0 idf="" args=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --deep) deep=1 ;;
      --drill) drill=1 ;;
      --identity) shift; idf="${1:-}" ;;
      -*) err "unknown option: $1"; return 2 ;;
      *) name="$1" ;;
    esac
    shift
  done
  if [ "$deep" = 1 ] || [ "$drill" = 1 ]; then
    idf="$(bk_identity "$idf")" || return 1
    if [ "$drill" = 1 ]; then args+=(--drill); fi
    bk_opening bk_engine_id "$idf" verify "$name" "${args[@]}"
    return
  fi
  bk_engine verify "$name"
}

bk_download() {
  local name="${1:-}" dir f
  [ -n "$name" ] || { err "usage: melorin backup download NAME [DIR]"; return 2; }
  dir="$(bk_path "${2:-}")"; [ -n "$dir" ] || dir="${ORIG_PWD:-$PWD}"   # no DIR: where the operator stands, not the install folder
  name="$(basename "$name")"; [[ "$name" == *.mbk.age ]] || name="$name.mbk.age"
  [ -d "$dir" ] || { err "not a directory: $dir"; return 1; }
  for f in "$name" "$name.sha256" "$name.meta.json"; do
    if compose run -T --rm --no-deps backup cat "/app/var/backups/$f" </dev/null > "$dir/$f.part" 2>/dev/null; then
      mv "$dir/$f.part" "$dir/$f"
    else
      rm -f "$dir/$f.part"
      [ "$f" = "$name" ] && { err "could not read $name (is the name right? melorin backup list)"; return 1; }
    fi
  done
  ( cd "$dir" && sha256sum --check "$name.sha256" >/dev/null 2>&1 ) || warn "the checksum file does not match (or is missing); run: melorin backup verify"
  ok "Saved $dir/$name  (it is encrypted; the key to open it is secrets/backup/age-identity.txt)"
}

# ---------------------------------------------------------------- the backup key
# secrets/backup/age-identity.txt is the ONLY thing that opens a backup. These helpers make it easy to get a copy off the server,
# check the copy and remember that the operator confirmed it. var/backup-key-saved holds the sha256 of that file, never the key.
bk_key_sha() { sha256sum "$1" | awk '{print $1}'; }
bk_key_mark() { # bk_key_mark FIELD -> value from var/backup-key-saved (sha256, saved_at, removed_at)
  [ -f "$APP_DIR/var/backup-key-saved" ] || return 0
  sed -n "s/^$1=//p" "$APP_DIR/var/backup-key-saved" | tail -n1
}
bk_key_mark_write() { # bk_key_mark_write SHA SAVED_AT [REMOVED_AT]
  mkdir -p "$APP_DIR/var" || return 1
  ( umask 022; { printf 'sha256=%s\nsaved_at=%s\n' "$1" "$2"; [ -z "${3:-}" ] || printf 'removed_at=%s\n' "$3"; } > "$APP_DIR/var/backup-key-saved" )
}
bk_key_state() { # saved | unconfirmed | stale | removed | missing
  local f="$APP_DIR/secrets/backup/age-identity.txt"
  if [ -s "$f" ]; then
    [ -f "$APP_DIR/var/backup-key-saved" ] || { echo unconfirmed; return 0; }
    # the confirmation is about these exact bytes (also when the file was removed once and then put back from that copy)
    if [ "$(bk_key_sha "$f")" = "$(bk_key_mark sha256)" ]; then echo saved; else echo stale; fi
  elif [ -n "$(bk_key_mark removed_at)" ]; then echo removed
  else echo missing
  fi
}
bk_is_tty() { [ -t 0 ] && [ -t 1 ]; }
bk_ssh_addr() { # "HOST PORT": the address the operator used to reach this server
  local host="" port=""
  if [ -n "${SSH_CONNECTION:-}" ]; then read -r _ _ host port <<<"$SSH_CONNECTION"; fi
  [ -n "$host" ] || host="$(hostname -I 2>/dev/null | awk '{print $1}')"
  printf '%s %s\n' "${host:-YOUR-SERVER-ADDRESS}" "${port:-22}"
}
bk_scp_hint() { # the command the operator runs ON THEIR COMPUTER to fetch the key
  local host port opt="" id="$APP_DIR/secrets/backup/age-identity.txt"
  read -r host port <<<"$(bk_ssh_addr)"
  if [[ "$host" == *:* ]]; then host="[$host]"; fi
  if [ "$port" != 22 ]; then opt="-P $port "; fi
  printf 'scp %sroot@%s:%s ./age-identity.txt\n' "$opt" "$host" "$id"
}
bk_key_status_line() { # one line for `melorin status`
  case "$(bk_key_state)" in
    saved) echo "  Backup key: on this server; your off-server copy was confirmed on $(bk_key_mark saved_at | cut -c1-10)" ;;
    unconfirmed) warn "Backup key: NOT yet confirmed off-server."; warn "Run: melorin backup key" ;;
    stale) warn "Backup key: the file changed since you saved it - copy it again: melorin backup key" ;;
    removed) echo "  Backup key: not on this server (removed on purpose on $(bk_key_mark removed_at | cut -c1-10)); restore needs your copy" ;;
    *) warn "Backup key missing (secrets/backup/age-identity.txt): without it no backup can be restored. Run: melorin backup key" ;;
  esac
}
bk_key_reminder() { # after a backup: say so while nobody has shown that the key exists off this server
  case "$(bk_key_state)" in
    unconfirmed|stale)
      warn "No copy of your backup key OFF this server"
      warn "is confirmed: without it this backup is lost."
      warn "Run: melorin backup key" ;;
  esac
  return 0
}

bk_key() { # bk_key [show|saved [SHA256_PREFIX]|remove]
  local sub="${1:-}"; [ $# -gt 0 ] && shift
  case "$sub" in
    "") bk_key_guide ;;
    show) bk_key_show ;;
    saved) bk_key_saved "$@" ;;
    remove) bk_key_remove ;;
    -h|--help|help) usage_backup ;;
    *) err "usage: melorin backup key [show|saved|remove]"; return 2 ;;
  esac
}

bk_key_guide() {
  local id="$APP_DIR/secrets/backup/age-identity.txt" st sha
  st="$(bk_key_state)"
  echo
  echo "BACKUP KEY - the only thing that can open your backups"
  echo "  Backups are encrypted so that only the matching PRIVATE key can decrypt them. If it is lost, every backup is useless -"
  echo "  here and on any new server. (Each backup also carries this installation's data-encryption key(s), so a restore on a"
  echo "  NEW server can read bot tokens and other secrets.)"
  echo
  case "$st" in
    removed)
      echo "  Status    : NOT on this server (removed on purpose on $(bk_key_mark removed_at | cut -c1-10))."
      echo "  To restore, bring your copy:  melorin restore --from FILE --identity /path/to/age-identity.txt" ;;
    missing)
      warn "The private key is NOT on this server and nothing says you kept a copy. Without it no backup can be restored."
      echo "  If you have it, restore with:  melorin restore --from FILE --identity /path/to/age-identity.txt" ;;
    *)
      sha="$(bk_key_sha "$id")"
      echo "  File      : $id"
      echo "  sha256    : $sha"
      case "$st" in
        saved) ok "Your off-server copy was confirmed on $(bk_key_mark saved_at | cut -c1-10)." ;;
        stale) warn "The key file changed since you saved it (a new signing key was added): copy it again." ;;
        *) warn "Not confirmed yet: nothing proves that a copy exists OFF this server." ;;
      esac
      echo
      echo "  1) On YOUR computer (not on this server), copy the file:"
      echo "       $(bk_scp_hint)"
      echo "     (if you reach this server by another address or user, use that one)"
      echo "     (no scp? WinSCP or FileZilla over SFTP work too; or show it here and paste it into a password manager: melorin backup key show)"
      echo "  2) Check that the copy is intact: its sha256 must start with ${sha:0:8}"
      echo "       Linux:   sha256sum age-identity.txt"
      echo "       macOS:   shasum -a 256 age-identity.txt"
      echo "       Windows: Get-FileHash age-identity.txt        (PowerShell)"
      echo "  3) Tell Melorin you have it:   melorin backup key saved"
      echo "     Keep it in a password manager, not only on this server. Once it is safe you may take it off this server: melorin backup key remove" ;;
  esac
  echo
  echo "Every backup is also SIGNED, and a restore refuses one that is not. Your copy of the key file must contain this line:"
  bk_engine key || { err "Could not read the backup signing key (secrets/backup/signing-key.pem). Re-run: melorin install"; return 1; }
}

bk_key_show() { # prints the private key ONCE, on a terminal only: it must never land in a pipe, a log or a transcript
  local f="$APP_DIR/secrets/backup/age-identity.txt" a
  [ -s "$f" ] || { err "The private key is not on this server."; return 1; }
  bk_is_tty || { err "Showing the key needs an interactive terminal: it must never end up in a log or a pipe. Copy the file instead (melorin backup key)."; return 1; }
  warn "Anyone who sees this text AND has one of your backups can read all your data. Check that nobody is looking at your screen."
  bk_ask "Show the key now? [y/N] " a || return 1
  [[ "$a" =~ ^[Yy] ]] || { UI_CANCELLED=1; info "Cancelled; nothing was shown."; return 0; }
  echo "-------- begin age-identity.txt (copy everything between the lines) --------"
  cat "$f"
  echo "--------- end age-identity.txt ---------"
  echo "sha256 of this file: $(bk_key_sha "$f")"
  echo "Save it as a text note in a password manager, then run: melorin backup key saved"
}

# The operator's own statement, typed on purpose. It catches a damaged or foreign copy only if they hash THEIR copy (the server cannot
# see it, and the guide shows the expected value), so nothing here claims that the copy was verified.
bk_key_saved() { # bk_key_saved [SHA256_PREFIX]: record that a copy exists, given the start of its sha256
  local f="$APP_DIR/secrets/backup/age-identity.txt" want got="${1:-}"
  [ -s "$f" ] || { err "The private key is not on this server, so there is nothing to confirm."; return 1; }
  want="$(bk_key_sha "$f")"
  if [ -z "$got" ]; then
    [ "${NONINTERACTIVE:-0}" != 1 ] || { err "usage: melorin backup key saved SHA256_PREFIX   (the first 8 or more characters of the sha256 of YOUR copy)"; return 2; }
    bk_ask "The first 8 characters of the sha256 of YOUR copy of the key: " got || return 1
    [ -n "$got" ] || { UI_CANCELLED=1; info "Nothing was changed."; return 1; }
  fi
  got="$(printf '%s' "$got" | tr 'A-F' 'a-f' | tr -d '[:space:]')"
  if [ "${#got}" -lt 8 ] || [[ ! "$got" =~ ^[0-9a-f]+$ ]] || [[ "$want" != "$got"* ]]; then
    err "That does not match the key on this server (give at least 8 characters of the sha256 of your copy). Your copy may be damaged or from another server. Nothing was recorded."
    return 1
  fi
  bk_key_mark_write "$want" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" || { err "Could not write var/backup-key-saved."; return 1; }
  ok "Recorded: your copy of the key matches this server's (sha256 ${want:0:8}...)."
}

bk_key_remove() { # takes the private key off this server (only after a confirmed copy)
  local f="$APP_DIR/secrets/backup/age-identity.txt" a
  [ -s "$f" ] || { err "The private key is not on this server."; return 1; }
  if [ "$(bk_key_state)" != saved ]; then
    err "Not now: first confirm that you hold an intact copy, it is your only way back to the backups:  melorin backup key  then  melorin backup key saved"
    return 1
  fi
  [ "${NONINTERACTIVE:-0}" != 1 ] || { err "Removing the key needs an interactive terminal."; return 1; }
  echo "This deletes the private key from THIS server. Afterwards:"
  echo "  - new backups still work (they only need the public key) and 'melorin backup verify' still checks checksums"
  echo "  - restoring, and 'verify --deep', need your copy:  --identity /path/to/age-identity.txt"
  echo "  - if your copy is lost, nobody can open the backups"
  echo "Also delete any other copy you made on this server."
  bk_ask "To delete it, type the first 8 characters of the sha256 of your copy (anything else cancels): " a || return 1
  a="$(printf '%s' "$a" | tr 'A-F' 'a-f' | tr -d '[:space:]')"
  if [ "${#a}" -lt 8 ] || [[ "$(bk_key_sha "$f")" != "$a"* ]]; then UI_CANCELLED=1; info "Cancelled; nothing was changed."; return 0; fi
  bk_key_mark_write "$(bk_key_mark sha256)" "$(bk_key_mark saved_at)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" || { err "Could not write var/backup-key-saved; the key was left in place."; return 1; }
  shred -u "$f" 2>/dev/null || rm -f "$f"
  if [ -e "$f" ]; then err "Could not delete $f"; return 1; fi
  ok "The private key is no longer on this server. Keep your copy safe; restore needs it: melorin restore --from FILE --identity /path/to/age-identity.txt"
}

# ---------------------------------------------------------------- restore
bk_rollback_now() { bk_engine restore rollback; } # the services must already be stopped by the caller

bk_restore_env() { if [ -f var/env.before-restore ]; then cp -p var/env.before-restore .env && bk_drop_env_copy && info "Restored .env from before the restore."; fi; }

bk_pending_phase() { bk_engine restore status 2>/dev/null | bk_json_get phase; }

# ---------------------------------------------------------------- opening a backup FILE: the operator does not need to know which key
# A backup made on another server opens only with that server's key, and operators usually bring both files together. So when no key was
# named, every age identity lying next to the file (or in the usual places) is tried before anyone is asked about "keys".
BK_KEY_DIRS=("${BK_KEY_DIRS[@]:-/root}")
bk_key_candidates() { # bk_key_candidates FILE -> key files, one per line: this server's own first, no two with the same secret
  local d f sum seen=" " list=()
  for d in "$APP_DIR/secrets/backup/age-identity.txt" "$(dirname "$1")"/* "${ORIG_PWD:-$PWD}"/* "${BK_MOVE_DIR:-/root/melorin-move}"/* "${BK_KEY_DIRS[@]}"; do
    if [ -d "$d" ]; then list=("$d"/*); else list=("$d"); fi
    for f in "${list[@]}"; do
      if [ ! -f "$f" ] || [ "$(stat -c %s "$f" 2>/dev/null || echo 999999)" -gt 8192 ] || ! grep -q '^AGE-SECRET-KEY-' "$f" 2>/dev/null; then continue; fi
      sum="$(grep -E '^(AGE-SECRET-KEY-|# melorin-backup-verify-key:)' "$f" | sha256sum | cut -c1-64)"
      [[ "$seen" != *" $sum "* ]] || continue
      seen="$seen$sum "
      printf '%s\n' "$f"
    done
  done
}

bk_open_file() { # bk_open_file FILE KEY_OR_EMPTY INTERACTIVE -> BK_REF (catalog name) and BK_IDF (the key that opened it)
  local file="$1" given="$2" interactive="$3" idf errf name="" answer cands=() i=0
  BK_REF=""; BK_IDF=""
  if [ -n "$given" ]; then cands=("$given"); else mapfile -t cands < <(bk_key_candidates "$file"); fi
  errf="$(mktemp)" || return 1
  compose run -T --rm --no-deps backup sh -c "mkdir -p \"\$(dirname $BK_INCOMING)\" && umask 077 && cat > $BK_INCOMING" <"$file" \
    || { rm -f "$errf"; err "Could not hand the file to the backup service."; return 1; }
  while true; do
    while [ "$i" -lt "${#cands[@]}" ]; do
      idf="${cands[$i]}"; i=$((i + 1))
      if name="$(bk_engine_id "$idf" import "$BK_INCOMING" 2>"$errf" | tail -n1)" && [ -n "$name" ]; then
        BK_REF="$name"; BK_IDF="$idf"; break 2
      fi
      name=""
      grep -qE '\[(identity_mismatch|identity_missing|bundle_unauthentic)\]' "$errf" || break 2   # not a key problem: another key cannot help
    done
    [ -z "$given" ] && [ "$interactive" = 1 ] || break
    warn "This backup was made on another server, and its key file was not found here."
    echo "     The key is the file /opt/melorin/secrets/backup/age-identity.txt of the OLD server (or your saved copy)."
    echo "     Put it on this server (any name, e.g. /root/old-key.txt) and give its path."
    bk_ask "Path of the old key file (Enter = I put it in /root, search again; q = stop): " answer || break
    [[ ! "$answer" =~ ^[Qq]$ ]] || { UI_CANCELLED=1; break; }
    if [ -z "$answer" ]; then
      mapfile -t cands < <(bk_key_candidates "$file"); i=0
    elif [ -f "$(bk_path "$answer")" ]; then cands+=("$(bk_path "$answer")")
    else err "File not found: $(bk_path "$answer")"
    fi
  done
  compose run -T --rm --no-deps backup rm -f "$BK_INCOMING" </dev/null >/dev/null 2>&1 || true
  if [ -z "$BK_REF" ]; then
    if [ -s "$errf" ]; then cat "$errf" >&2; bk_key_hint "$errf"; else err "No key file was found that could open this backup."; fi
    rm -f "$errf"; return 1
  fi
  rm -f "$errf"
  [ "$BK_IDF" = "$APP_DIR/secrets/backup/age-identity.txt" ] || info "Opened with the key file $BK_IDF"
  return 0
}

# What a failed attempt to open a bundle most likely means, in the operator's terms. $1 = the engine's messages, as captured.
bk_key_hint() {
  if grep -q '\[identity_mismatch\]' "$1"; then
    err "This key cannot open that backup. A backup made on ANOTHER server opens only with THAT server's key:"
    err "  take secrets/backup/age-identity.txt from the old server (or your saved copy), put it on this server, then run"
    err "  melorin restore --from BACKUP-FILE --identity /path/to/old-age-identity.txt   (menu: give that path as 'Key file')"
  elif grep -q '\[bundle_unauthentic\]' "$1"; then
    err "That key file does not vouch for the signature of this backup. If it comes from another server, use that server's"
    err "  complete key FILE: it has '# melorin-backup-verify-key:' lines that the AGE-SECRET-KEY line alone does not carry."
    err "  If that does not apply, do not restore this file: it may have been altered."
  elif grep -q '\[identity_missing\]' "$1"; then
    err "That is not an age key file (no AGE-SECRET-KEY line). Give the age-identity.txt of the server that made the backup."
  fi
}
# bk_opening COMMAND... : run an engine call that opens a bundle. Its stdout passes through; its messages are shown when it ends,
# followed on failure by what they mean.
bk_hint_not_here() {
  err "That backup is not on THIS server. A backup made on another server has to be brought here first:"
  echo "       melorin move     (fetches a fresh backup and its key from the old server)" >&2
  echo "       melorin restore --from /path/to/FILE.mbk.age --identity /path/to/old-server-key.txt" >&2
  echo "     The backups that are here: melorin backup list" >&2
}
bk_opening() {
  local errf rc=0
  errf="$(mktemp)" || { "$@"; return; }
  "$@" 2>"$errf" || rc=$?
  cat "$errf" >&2
  [ "$rc" = 0 ] || bk_key_hint "$errf"
  [ "$rc" = 0 ] || ! grep -q "backup_not_found" "$errf" || bk_hint_not_here
  rm -f "$errf"
  return "$rc"
}

_do_restore() {
  installed || { err "Not installed yet. Install first (melorin install), then restore."; return 1; }
  local ref="latest" idf="" from="" yes="${ASSUME_YES:-0}" keep_prev=0 action="apply" flags=() domain="" skip_dns="${OPT_SKIP_DNS:-0}" paused=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --identity) shift; idf="${1:-}" ;;
      --from) shift; from="${1:-}" ;;
      --yes|-y) yes=1 ;;
      --no-safety-backup) flags+=(--no-safety-backup) ;;
      --allow-key-mismatch) flags+=(--allow-key-mismatch) ;;
      --keep-previous) keep_prev=1 ;;
      --domain) shift; domain="${1:-}"
        case "$domain" in
          keep|backup) flags+=(--domain "$domain") ;;
          *) err "--domain takes 'keep' (this server's domains stay) or 'backup' (take the backup's)"; return 2 ;;
        esac ;;
      --skip-dns-check) skip_dns=1 ;;
      --start-paused) paused=1 ;;
      --status|--commit|--rollback) action="${1#--}" ;;
      -h|--help) usage_backup; return 0 ;;
      -*) err "unknown option: $1"; return 2 ;;
      *) ref="$1" ;;
    esac
    shift
  done
  # `melorin restore /path/melorin-....mbk.age` means --from (a name from `melorin backup list` never contains a slash)
  if [ -z "$from" ] && [[ "$ref" == */* ]]; then from="$ref"; ref="latest"; fi
  # a bundle named on the command line that lies right here (where the operator stands, or where `melorin move` keeps them) is meant
  if [ -z "$from" ] && [[ "$ref" == melorin-*.mbk.age ]]; then
    local here="${BK_MOVE_DIR:-/root/melorin-move}" cand
    for cand in "$(bk_path "$ref")" "$here/$ref"; do
      [ -f "$cand" ] || continue
      info "Using the file $cand"
      [ -n "$idf" ] || [ "$cand" != "$here/$ref" ] || [ ! -s "$here/age-identity.txt" ] || idf="$here/age-identity.txt"   # the key brought with it
      from="$cand"; ref="latest"; break
    done
  fi
  case "$action" in
    status) bk_engine restore status; return $? ;;
    commit)
      local crc=0
      bk_engine restore commit || crc=$?
      [ "$crc" = 0 ] && bk_drop_env_copy
      return "$crc" ;;
    rollback)
      # ask BEFORE stopping anything: with nothing to undo (never restored, or already accepted) a stop would only take the system down
      local phase; phase="$(bk_pending_phase)" || phase=""
      case "$phase" in
        swapped|swapping) ;;
        none) warn "There is no restore waiting to be accepted or undone. Nothing was changed; the services keep running."; return 1 ;;
        *) err "Could not read the state of the restore (melorin restore --status). Nothing was changed; the services keep running."; return 1 ;;
      esac
      bk_writers_stop || return 1
      if bk_rollback_now; then
        bk_restore_env
        bk_pause_clear   # the previous data is live again, with its own bots and jobs
        bk_writers_start; ok "Rolled back; the previous data is live again."; return 0
      fi
      err "Rollback failed. The services stay stopped. Check: melorin restore --status"; return 2 ;;
  esac

  if [ -n "$from" ]; then
    from="$(bk_path "$from")"
    [ -f "$from" ] || { err "File not found: $from"; err "  (a relative path is taken from the folder you ran melorin in: ${ORIG_PWD:-$PWD})"; return 1; }
  fi
  # with --from the key may be one of several files and is found below; without it there is one key, and it must exist
  if [ -n "$idf" ] || [ -z "$from" ]; then idf="$(bk_identity "$idf")" || return 1; fi
  compose up -d --wait postgres redis >/dev/null 2>&1 || { err "PostgreSQL / Redis could not be started."; return 1; }
  # A restore that was never accepted or undone still needs its way back (the previous database, uploads and the .env copy). Refuse here,
  # before anything is stopped or that copy is touched: the engine would refuse too, but only after both had happened.
  local pending; pending="$(bk_pending_phase)" || pending=""
  case "$pending" in
    none) ;;
    "") err "Could not read the state of an earlier restore (melorin restore --status). Nothing was changed."; return 1 ;;
    *) err "A previous restore is still pending. Keep it ('melorin restore --commit') or undo it ('melorin restore --rollback') first. Nothing was changed."; return 1 ;;
  esac
  if [ -n "$from" ]; then
    info "Opening $from ..."
    local ask=1
    if [ "$yes" = 1 ] || [ "${NONINTERACTIVE:-0}" = 1 ]; then ask=0; fi
    bk_open_file "$from" "$idf" "$ask" || { err "Could not open that file (the reason is above). Nothing was changed."; return 1; }
    ref="$BK_REF"; idf="$BK_IDF"
  fi

  info "Checking the backup (decrypting and verifying everything; nothing is changed yet)..."
  local plan
  plan="$(bk_opening bk_engine_id "$idf" restore plan "$ref" "${flags[@]}")" || { err "The backup was refused (reason above). Nothing was changed."; return 1; }
  # From here on use the exact file that was just checked and is shown below. `latest` is resolved again by every engine call, and the
  # services keep running while the operator reads the summary: a scheduled backup finishing meanwhile (of the very damage being undone)
  # would otherwise be restored in its place.
  ref="$(printf '%s' "$plan" | bk_json_get backup)"
  [[ "$ref" =~ ^melorin-[0-9]{8}T[0-9]{6}Z(-[0-9]+)?\.mbk\.age$ ]] || { err "Could not read which backup was checked. Nothing was changed."; return 1; }
  echo
  echo "  Backup        $(printf '%s' "$plan" | bk_json_get backup)"
  echo "  Taken         $(printf '%s' "$plan" | bk_json_get created_at)  ($(printf '%s' "$plan" | bk_json_get age_hours) hours ago)"
  echo "  Contains      $(printf '%s' "$plan" | bk_json_get rows_total) database rows, $(printf '%s' "$plan" | bk_json_get storage_files) uploaded files"
  echo "  Schema        $(printf '%s' "$plan" | bk_json_get alembic_revision) ($(printf '%s' "$plan" | bk_json_get revision_state))"
  local live; live="$(printf '%s' "$plan" | bk_json_get live_rows_total)"
  if [ -n "$live" ] && [ "$live" != "null" ]; then echo "  Replaces      the current system ($live rows) - everything since the backup is lost"; fi
  case "$(printf '%s' "$plan" | bk_json_get key_action)" in
    add_previous) echo "  Encryption    the backup's key will be added to MELORIN_ENCRYPTION_KEY_PREVIOUS" ;;
    unreadable) warn "the encryption key differs and is not in the backup: secrets stored encrypted will be unreadable" ;;
  esac
  local key_action; key_action="$(printf '%s' "$plan" | bk_json_get key_action)"
  local interactive=1
  if [ "$yes" = 1 ] || [ "${NONINTERACTIVE:-0}" = 1 ]; then interactive=0; fi
  bk_domain_plan "$plan" "$domain" "$skip_dns" "$interactive" || return 1
  if [ "$BK_DOMAIN" = backup ] && [ -z "$domain" ]; then flags+=(--domain backup); fi   # chosen at the prompt; an explicit --domain is in flags already
  local same_address=0   # 1: the system ends up on the domains of the server that made the backup (for the next-steps box)
  case "$(printf '%s' "$plan" | bk_json_get domain_action):$BK_DOMAIN" in same:*|backup:*|keep:backup) same_address=1 ;; esac
  echo
  if [ "$yes" != 1 ] && [ "${BK_CONFIRMED:-0}" != 1 ]; then
    if [ "${NONINTERACTIVE:-0}" = 1 ]; then err "Refusing to restore without a terminal; add --yes to confirm."; return 1; fi
    local ans; bk_ask "This REPLACES all current data. Type RESTORE to continue: " ans || { info "Cancelled; nothing changed."; return 1; }
    [ "$ans" = "RESTORE" ] || { UI_CANCELLED=1; info "Cancelled; nothing changed."; return 1; }
  fi

  bk_writers_stop || return 1
  # a dropped SSH session must not leave the system half-restored with its services stopped
  trap '' HUP
  bk_drop_env_copy   # a copy left by an older restore must never be put back by this one
  local out rc=0
  out="$(bk_engine_id "$idf" restore apply "$ref" "${flags[@]}")" || rc=$?
  case "$rc" in
    0) ;;
    4) err "The restore failed after switching and the PREVIOUS state was put back."; bk_writers_start; return 1 ;;
    5) err "The restore failed AND the previous state is not confirmed back (the automatic rollback failed, or PostgreSQL could not be asked). The services stay stopped."
       err "Look at: melorin restore --status ; then try: melorin restore --rollback"; return 2 ;;
    2) err "The restore was refused or failed before anything changed."; bk_writers_start; return 1 ;;
    *) bk_after_crash "$rc"; return $? ;;
  esac
  local line k v bad=""
  while IFS= read -r line; do   # validate every requested change BEFORE .env is touched
    case "$line" in
      ENV\ *) k="${line#ENV }"; v="${k#*=}"; k="${k%%=*}"; bk_env_update_ok "$k" "$v" || bad="${bad:+$bad }${k:-?}" ;;
    esac
  done <<<"$out"
  if [ -n "$bad" ]; then
    err "The backup asked for a change to .env that is not allowed ($bad); .env was not changed."
    bk_roll_back_restore; return $?
  fi
  while IFS= read -r line; do
    case "$line" in
      ENV\ *) k="${line#ENV }"; v="${k#*=}"; k="${k%%=*}"; bk_keep_env_copy; env_set "$k" "$v" && info "Updated $k in .env" ;;
    esac
  done <<<"$out"
  if ! bk_domain_after "$out"; then
    err "Could not update the URLs that follow from the domain in .env."
    bk_roll_back_restore; return $?
  fi

  info "Starting the services (the background jobs wait until the restored data is verified)..."
  if bk_front_start && bk_wait_core_ready "${BK_READY_TIMEOUT:-180}" && bk_engine restore verify-live >/dev/null; then
    if [ "$paused" = 1 ]; then bk_restore_paused "$out" || return $?; bk_next_offer "$idf" 1 "$key_action" "$same_address"; return 0; fi
    if bk_jobs_start; then bk_pause_clear   # the jobs run now: a mark left by an earlier paused restore would only be wrong
    else warn "Some background services did not start; check: melorin status"; fi
    # The data is verified. Now that the jobs run, the full readiness (worker heartbeat included) must follow. If it does not, the data is not
    # at fault: keep the way back open and let the operator decide, instead of undoing a good restore or declaring it finished.
    if ! bk_wait_ready "${BK_JOBS_TIMEOUT:-120}"; then
      warn "The restored data was verified, but the background services did not report healthy (see: melorin status)."
      warn "The restore is still pending. Accept it with 'melorin restore --commit' once the services are healthy, or undo it with 'melorin restore --rollback'."
      return 3
    fi
    if [ "$keep_prev" = 1 ]; then
      ok "Restored. The previous data is kept; accept with 'melorin restore --commit' or undo with 'melorin restore --rollback'."
    elif bk_engine restore commit >/dev/null; then
      bk_drop_env_copy
      info "The previous copy of the database and uploads was removed."
      ok "Restore complete."
    else
      warn "Restored and healthy, but the previous copy could not be removed: the restore is still pending and the next one is refused until you run 'melorin restore --commit' (or --rollback)."
    fi
    local safety; safety="$(printf '%s' "$out" | sed -n 's/^RESULT .*"safety_backup": "\([^"]*\)".*/\1/p')"
    if [ -n "$safety" ]; then info "Undo point: a backup of the state before the restore is $safety (melorin restore $safety)."; fi
    bk_next_offer "$idf" 0 "$key_action" "$same_address"
    return 0
  fi
  err "The restored system did not become healthy - rolling back."
  bk_roll_back_restore
}

# The end of a restore --start-paused: the data was verified, the jobs stay down, the way back stays open.
bk_restore_paused() { # bk_restore_paused ENGINE_OUTPUT
  local safety
  bk_pause_mark restore || { err "Could not write var/paused; the bots and jobs were not started, but the system is not marked paused."; return 3; }
  ok "Restored and verified. The system is PAUSED: the panel answers, the Telegram bots and the background jobs are NOT running."
  info "The restore is still pending, so the previous data can be put back: melorin restore --rollback"
  info "When the old server is off and your DNS points here:  melorin resume"
  safety="$(printf '%s' "$1" | sed -n 's/^RESULT .*"safety_backup": "\([^"]*\)".*/\1/p')"
  if [ -n "$safety" ]; then info "Undo point: a backup of the state before the restore is $safety (melorin restore $safety)."; fi
  return 0
}

# `trap '' HUP` (set while a restore runs, so a dropped SSH session cannot strand it) must not outlive the restore: in the interactive menu
# this function returns to the same shell, which would keep ignoring HUP for the rest of the session.
do_restore() {
  local rc=0 lock_fd
  case " $* " in *" --status "*|*" --help "*|*" -h "*) _do_restore "$@"; return $? ;; esac   # read-only: allowed at any time
  bk_host_lock || return 1
  _do_restore "$@" || rc=$?
  trap - HUP
  bk_host_unlock
  return "$rc"
}

# One host command at a time may stop and start the services. The engine has its own lock, but a second `melorin restore` that is refused by
# it would still run its own way back - starting the writers in the middle of the first one's database swap.
bk_host_lock() {
  if ! mkdir -p var || ! exec {lock_fd}>>var/.restore.lock; then err "Cannot create var/.restore.lock."; return 1; fi
  flock -n "$lock_fd" && return 0
  exec {lock_fd}>&-
  err "Another restore (or update) is running on this server; wait for it to finish. Nothing was changed."
  return 1
}
bk_host_unlock() { exec {lock_fd}>&-; }
bk_locked() { # bk_locked COMMAND... : run it while holding the host lock (update must not restart the services under a restore)
  local lock_fd rc=0
  bk_host_lock || return 1
  "$@" || rc=$?
  bk_host_unlock
  return "$rc"
}

# Undo a swapped restore: stop everything, put the previous data (and .env) back, start again.
bk_roll_back_restore() {
  bk_writers_stop || return 2
  if bk_rollback_now; then
    bk_restore_env
    bk_writers_start; err "Rolled back: the system runs on the previous data again."; return 1
  fi
  err "Rollback failed. The services stay stopped. Check: melorin restore --status"; return 2
}

# The engine ended in a way it does not report itself (killed, out of memory, Docker error): ask it what state it left behind.
bk_after_crash() {
  err "The restore process stopped unexpectedly (exit $1)."
  local phase; phase="$(bk_pending_phase)" || phase=""
  case "$phase" in
    none) info "Nothing was switched."; bk_writers_start; return 1 ;;
    swapping|swapped)
      info "It had started switching; putting the previous data back..."
      if bk_rollback_now; then bk_restore_env; bk_writers_start; err "Rolled back: the system runs on the previous data again."; return 1; fi ;;
  esac
  err "The state could not be repaired automatically. The services stay stopped. Check: melorin restore --status"
  return 2
}

bk_menu_restore() { # asks which backup (a name from the list, or the path of a file) and which key; relative paths: from ORIG_PWD
  local c f k args=()
  echo "A restore replaces all current data. You first see what the backup holds, and nothing changes until you type RESTORE."
  bk_ask "Backup name (Enter = latest), the path of a backup file, or q to cancel: " c || return 0
  [[ ! "$c" =~ ^[Qq]$ ]] || { UI_CANCELLED=1; info "Nothing was changed."; return 0; }
  if [ -z "$c" ]; then args=(latest)
  else
    f="$(bk_path "$c")"
    if [ -f "$f" ]; then args=(--from "$f")
    elif [[ "$c" == */* ]]; then
      err "File not found: $f"; err "  (a relative path is taken from the folder you ran melorin in: ${ORIG_PWD:-$PWD})"; return 1
    else args=("$c"); fi
  fi
  # A file finds its key by itself (bk_open_file asks only when none fits). Only a catalog backup on a server without its key needs the path.
  if [ "${args[0]}" != --from ] && [ ! -s "$APP_DIR/secrets/backup/age-identity.txt" ]; then
    bk_ask "This server has no backup key. Path of your copy of age-identity.txt: " k || return 0
    [ -z "$k" ] || args+=(--identity "$(bk_path "$k")")
  fi
  do_restore "${args[@]}"
}
