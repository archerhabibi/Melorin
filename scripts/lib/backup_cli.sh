#!/usr/bin/env bash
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
bk_path() { # bk_path PATH -> absolute path (a relative one is taken from the folder melorin was started in); nothing for an empty PATH
  case "${1:-}" in
    "") return 0 ;;
    /*) printf '%s\n' "$1" ;;
    "~"|"~/"*) printf '%s\n' "${HOME:-/root}${1#"~"}" ;;
    *) printf '%s\n' "${ORIG_PWD:-$PWD}/$1" ;;
  esac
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
bk_writers_start() { compose up -d --remove-orphans >/dev/null 2>&1; }

# After a restore the data is not trusted yet: bring up everything EXCEPT the job services first (a worker that wakes up on restored data can
# send a message or settle a refund a second time), check health, and only then start the jobs.
bk_front_start() {
  local svc front=()
  while IFS= read -r svc; do
    [ -n "$svc" ] || continue
    case " ${BK_JOBS[*]} " in *" $svc "*) ;; *) front+=("$svc") ;; esac
  done < <(compose config --services 2>/dev/null)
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
  melorin backup key                 where the decryption key is and how to keep it safe
melorin restore [NAME|latest] [--from FILE] [--identity FILE] [--yes] [--no-safety-backup] [--allow-key-mismatch] [--keep-previous]
melorin restore --status | --commit | --rollback
HELP
}

do_backup() {
  installed || { err "Not installed yet."; return 1; }
  local sub="${1:-now}"; [ $# -gt 0 ] && shift
  case "$sub" in
    now) info "Creating a backup (this can take a while for a big database)..."; bk_backup_now manual "$*" ;;
    list) bk_engine list ;;
    prune) bk_engine prune "$@" ;;
    pin|unpin) [ $# -ge 1 ] || { err "usage: melorin backup $sub NAME"; return 2; }; bk_engine "$sub" "$1" ;;
    verify) bk_verify "$@" ;;
    download) bk_download "$@" ;;
    key) bk_key ;;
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
    bk_engine_id "$idf" verify "$name" "${args[@]}"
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

bk_key() {
  local id="$APP_DIR/secrets/backup/age-identity.txt"
  echo "Backups are encrypted to the public key in secrets/backup/recipients.txt."
  if [ -s "$id" ]; then
    echo "The private key (needed to restore) is on THIS server: $id"
    warn "Copy it to a safe place OFF this server (password manager, another machine). A backup is only useful if the key survives the server."
  else
    ok "The private key is not on this server - good. Keep your copy safe; restore needs it: melorin restore --identity FILE"
  fi
  echo "Each backup also carries this installation's data-encryption key(s), so a restore on a NEW server can read bot tokens and other secrets."
  echo
  echo "Every backup is also SIGNED, and a restore refuses one that is not. Your copy of the private key file must contain this line:"
  bk_engine key || { err "Could not read the backup signing key (secrets/backup/signing-key.pem). Re-run: melorin install"; return 1; }
}

# ---------------------------------------------------------------- restore
bk_rollback_now() { bk_engine restore rollback; } # the services must already be stopped by the caller

bk_restore_env() { if [ -f var/env.before-restore ]; then cp -p var/env.before-restore .env && bk_drop_env_copy && info "Restored .env from before the restore."; fi; }

bk_pending_phase() { bk_engine restore status 2>/dev/null | bk_json_get phase; }

bk_import() { # bk_import IDENTITY FILE -> prints the catalog name of the imported bundle
  local name rc=0
  compose run -T --rm --no-deps backup sh -c "mkdir -p \"\$(dirname $BK_INCOMING)\" && umask 077 && cat > $BK_INCOMING" <"$2" || return 1
  name="$(bk_engine_id "$1" import "$BK_INCOMING" | tail -n1)" || rc=1
  compose run -T --rm --no-deps backup rm -f "$BK_INCOMING" </dev/null >/dev/null 2>&1 || true
  [ "$rc" = 0 ] && [ -n "$name" ] && printf '%s\n' "$name"
}

_do_restore() {
  installed || { err "Not installed yet. Install first (melorin install), then restore."; return 1; }
  local ref="latest" idf="" from="" yes="${ASSUME_YES:-0}" keep_prev=0 action="apply" flags=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --identity) shift; idf="${1:-}" ;;
      --from) shift; from="${1:-}" ;;
      --yes|-y) yes=1 ;;
      --no-safety-backup) flags+=(--no-safety-backup) ;;
      --allow-key-mismatch) flags+=(--allow-key-mismatch) ;;
      --keep-previous) keep_prev=1 ;;
      --status|--commit|--rollback) action="${1#--}" ;;
      -h|--help) usage_backup; return 0 ;;
      -*) err "unknown option: $1"; return 2 ;;
      *) ref="$1" ;;
    esac
    shift
  done
  # `melorin restore /path/melorin-....mbk.age` means --from (a name from `melorin backup list` never contains a slash)
  if [ -z "$from" ] && [[ "$ref" == */* ]]; then from="$ref"; ref="latest"; fi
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
        bk_writers_start; ok "Rolled back; the previous data is live again."; return 0
      fi
      err "Rollback failed. The services stay stopped. Check: melorin restore --status"; return 2 ;;
  esac

  if [ -n "$from" ]; then
    from="$(bk_path "$from")"
    [ -f "$from" ] || { err "File not found: $from"; err "  (a relative path is taken from the folder you ran melorin in: ${ORIG_PWD:-$PWD})"; return 1; }
  fi
  idf="$(bk_identity "$idf")" || return 1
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
    info "Importing $from ..."
    ref="$(bk_import "$idf" "$from")" || { err "Could not import that file (wrong key, or not a Melorin backup)."; return 1; }
  fi

  info "Checking the backup (decrypting and verifying everything; nothing is changed yet)..."
  local plan
  plan="$(bk_engine_id "$idf" restore plan "$ref" "${flags[@]}")" || { err "The backup was refused (reason above). Nothing was changed."; return 1; }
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
  echo
  if [ "$yes" != 1 ]; then
    if [ "${NONINTERACTIVE:-0}" = 1 ]; then err "Refusing to restore without a terminal; add --yes to confirm."; return 1; fi
    local ans; read -r -p "This REPLACES all current data. Type RESTORE to continue: " ans || return 1
    [ "$ans" = "RESTORE" ] || { info "Cancelled; nothing changed."; return 1; }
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

  info "Starting the services (the background jobs wait until the restored data is verified)..."
  if bk_front_start && bk_wait_core_ready "${BK_READY_TIMEOUT:-180}" && bk_engine restore verify-live >/dev/null; then
    bk_jobs_start || warn "Some background services did not start; check: melorin status"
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
    return 0
  fi
  err "The restored system did not become healthy - rolling back."
  bk_roll_back_restore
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

bk_menu_restore() { # asks which backup; a name from the list, or the path of a file (relative paths: from where melorin was started)
  local c f
  read -r -p "Backup name (Enter = latest) or the path of a backup file: " c || return 0
  [ -n "$c" ] || { do_restore latest; return; }
  f="$(bk_path "$c")"
  if [ -f "$f" ]; then do_restore --from "$f"
  elif [[ "$c" == */* ]]; then err "File not found: $f"; err "  (a relative path is taken from the folder you ran melorin in: ${ORIG_PWD:-$PWD})"
  else do_restore "$c"; fi
}

backup_menu() {
  local c
  while true; do
    echo
    echo "   1) Back up now        2) List backups       3) Verify latest (deep)"
    echo "   4) Restore a backup   5) Where is the key?  0) Back"
    read -r -p "Select: " c || return 0
    case "$c" in
      1) do_backup now; pause ;;
      2) do_backup list; pause ;;
      3) do_backup verify latest --deep; pause ;;
      4) bk_menu_restore; pause ;;
      5) bk_key; pause ;;
      0|q|"") return 0 ;;
      *) warn "Invalid choice." ;;
    esac
  done
}
