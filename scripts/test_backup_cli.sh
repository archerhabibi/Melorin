#!/usr/bin/env bash
# Offline test of the HOST-side orchestration in scripts/lib/backup_cli.sh (`melorin restore`): a fake `compose` stands in for Docker and the
# Python engine. Proves the order of operations and every way back: refusal changes nothing, a good restore updates .env and commits,
# failures roll back, a failed rollback leaves the services stopped, and nothing destructive happens without confirmation.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $*"; exit 1; }

APP_DIR="$T/app"; mkdir -p "$APP_DIR/secrets/backup" "$APP_DIR/var"; cd "$APP_DIR"
# shellcheck source=lib/common.sh
. "$SRC/scripts/lib/common.sh"   # valid_domain, the same validator the installer uses
base_env() { printf 'MELORIN_ENCRYPTION_KEY=current\nOTHER=1\nMELORIN_DOMAIN=new.example.com\nMELORIN_ADMIN_DOMAIN=admin.new.example.com\nMELORIN_STORE_WEB_URL=https://new.example.com\nMELORIN_PUBLIC_API_URL=https://new.example.com\nMELORIN_CORS_ORIGINS=["https://new.example.com","https://admin.new.example.com"]\n' > .env; }   # what the domain tests start from (earlier tests leave .env as they changed it)
base_env
printf 'AGE-SECRET-KEY-1TEST\n' > secrets/backup/age-identity.txt
LOG="$T/calls.log"
info() { echo "$*" >> "$T/info.log"; }; ok() { echo "$*" >> "$T/ok.log"; }; warn() { echo "$*" >> "$T/warn.log"; }; err() { echo "ERR: $*" >> "$T/err.log"; }; pause() { :; }
installed() { true; }
env_set() { sed -i "s|^$1=.*|$1=$2|" .env; grep -q "^$1=" .env || echo "$1=$2" >> .env; }
env_get() { sed -n "s/^$1=//p" .env | tail -n1; }
set_cors() { env_set MELORIN_CORS_ORIGINS "[\"https://$(env_get MELORIN_DOMAIN)\",\"https://$(env_get MELORIN_ADMIN_DOMAIN)\"]"; }   # as melorin.sh builds it
# DNS: this server is $SIP (set it to nothing: no probe answers). The two pairs of names are this server's own (new) and the backup's (old);
# DNS_NEW / DNS_OLD is the address each pair resolves to (set to nothing: does not resolve).
server_ip() { [ -n "${SIP-203.0.113.5}" ] && printf '%s' "${SIP-203.0.113.5}"; }
domain_ip() { case "$1" in
  new.example.com|admin.new.example.com) printf '%s' "${DNS_NEW-203.0.113.5}" ;;
  old.example.com|admin.old.example.com) printf '%s' "${DNS_OLD-198.51.100.7}" ;;
esac; }
export BK_POLL=0 BK_READY_TIMEOUT=1 BK_JOBS_TIMEOUT=1
# shellcheck source=lib/backup_cli.sh
. "$SRC/scripts/lib/backup_cli.sh"
# shellcheck source=lib/backup_domains.sh
. "$SRC/scripts/lib/backup_domains.sh"
# shellcheck source=lib/backup_pause.sh
. "$SRC/scripts/lib/backup_pause.sh"
# shellcheck source=lib/domain_cmd.sh
. "$SRC/scripts/lib/domain_cmd.sh"
# shellcheck source=lib/backup_move.sh
. "$SRC/scripts/lib/backup_move.sh"
confirm() { local a; read -r a || a=""; a="${a:-${2:-n}}"; [[ "$a" =~ ^[Yy] ]]; }   # melorin.sh's confirm, answered from stdin here
# the real DNS check and the real "apply now?" of melorin.sh (not copies): `melorin domain set` is built on them
eval "$(sed -n '/^check_dns() {/,/^}/p' "$SRC/melorin.sh")"
eval "$(sed -n '/^apply_env() {/,/^}/p' "$SRC/melorin.sh")"

PLAN='{
  "backup": "melorin-20261202T020000Z.mbk.age",
  "created_at": "2026-12-02T02:00:00+00:00",
  "rows_total": 1234,
  "storage_files": 56,
  "alembic_revision": "0001_initial_baseline",
  "revision_state": "current",
  "key_action": "add_previous",
  "live_rows_total": 99,
  "age_hours": 3.5
}'
compose() { # fake: logs every call, behaviour chosen by scenario variables
  echo "compose $*" >> "$LOG"
  case "$*" in *"--identity -"*) cat > "$T/identity.received" ;; esac
  case "$*" in
    *"config --services"*) printf 'postgres\nredis\napi\nworker\ntelegram_main\ntelegram_reseller\nbackup\ncaddy\n' ;;
    *"restore status"*)
      [ "${STATUS_EMPTY:-0}" = 1 ] && return 1
      local ph="${PHASE:-none}"   # PHASE: what an interrupted apply left behind; PRE_PHASE: what was pending before this run
      if grep -q "up -d --wait postgres redis" "$LOG" && ! grep -q "restore apply" "$LOG"; then ph="${PRE_PHASE:-none}"; fi
      printf '{\n  "phase": "%s"\n}\n' "$ph" ;;
    *"restore plan"*) [ "${PLAN_RC:-0}" = 0 ] && printf '%s\n' "${PLAN_OVERRIDE:-$PLAN}"; return "${PLAN_RC:-0}" ;;
    *"restore apply"*)
      if [ "${APPLY_RC:-0}" = 0 ]; then
        printf '%s\n' "${APPLY_ENV-ENV MELORIN_ENCRYPTION_KEY_PREVIOUS=old1,old2}"
        echo 'RESULT {"status": "swapped", "safety_backup": "melorin-20261202T030000Z.mbk.age"}'
      fi
      return "${APPLY_RC:-0}" ;;
    *"up -d --remove-orphans postgres"*) [ "${FRONT_RC:-0}" = 0 ] || { echo "dependency failed to start: container alertmanager is unhealthy" >&2; return "$FRONT_RC"; }; return 0 ;;
    *"up -d --remove-orphans worker"*) return "${JOBSTART_RC:-0}" ;;   # bk_jobs_start (the job services, never the front ones)
    *"ps --status running --services"*) local last="$*"; last="${last##* }"; case " ${RUNNING_JOBS:-} " in *" $last "*) echo "$last" ;; esac ;;
    *"restore verify-live"*) return "${VERIFY_RC:-0}" ;;
    *"restore commit"*) return "${COMMIT_RC:-0}" ;;
    *"restore rollback"*) return "${ROLLBACK_RC:-0}" ;;
    *"exec -T api python"*)
      # as in the real stack: the full /health/ready wants a worker heartbeat, so it cannot pass before the worker was started;
      # the core check (database + Redis) is what can pass before that
      if cat | grep -q "health/ready"; then grep -q "up -d --remove-orphans worker" "$LOG" || return 1; return "${JOBS_RC:-0}"; fi
      if [ -n "${READY_AFTER:-}" ]; then [ "$(grep -c 'exec -T api python' "$LOG")" -gt "$READY_AFTER" ]; return; fi   # an api still coming up
      return "${READY_RC:-0}" ;;
    *) return 0 ;;
  esac
}
run() { : > "$LOG"; : > "$T/err.log"; : > "$T/ok.log"; : > "$T/warn.log"; : > "$T/info.log"; cp .env "$T/env.orig"; set +e; "$@" >"$T/out.log" 2>&1; RC=$?; set -e; }
called() { grep -q -- "$1" "$LOG"; }
order() { # order A B -> A appears before B in the log
  local a b; a="$(grep -n -- "$1" "$LOG" | head -n1 | cut -d: -f1)"; b="$(grep -n -- "$2" "$LOG" | head -n1 | cut -d: -f1)"
  [ -n "$a" ] && [ -n "$b" ] && [ "$a" -lt "$b" ]
}
# shellcheck disable=SC2034  # OPT_SKIP_DNS is read by check_dns and _do_restore
reset() { rm -f var/paused; OPT_SKIP_DNS=0; unset RUNNING_JOBS JOBSTART_RC IMPORT_ERR PLAN_ERR FRONT_RC PLAN_RC APPLY_RC VERIFY_RC ROLLBACK_RC READY_RC READY_AFTER JOBS_RC PHASE STATUS_EMPTY APPLY_ENV COMMIT_RC PRE_PHASE PLAN_OVERRIDE DNS_NEW DNS_OLD SIP; cp "$T/env.orig" .env 2>/dev/null || true; rm -f var/env.before-restore; }

# 1 a refused plan changes nothing: the services are never stopped
PLAN_RC=2 run do_restore latest --yes
[ "$RC" = 1 ] || fail "refused plan should return 1 (got $RC)"
called "compose stop" && fail "services were stopped although the backup was refused"
echo "ok  1 refused backup: nothing stopped, nothing changed"; reset

# 2 a good restore: stop -> apply -> .env updated -> start -> verify -> commit
run do_restore latest --yes
[ "$RC" = 0 ] || fail "good restore returned $RC: $(cat "$T/err.log")"
order "compose stop" "restore apply" && order "restore apply" "compose up -d --remove-orphans" && order "compose up -d --remove-orphans" "restore commit" || fail "wrong order: $(cat "$LOG")"
grep -q '^MELORIN_ENCRYPTION_KEY_PREVIOUS=old1,old2$' .env || fail "engine's .env update was not applied"
grep -q '^OTHER=1$' .env || fail ".env lost another setting"
[ ! -f var/env.before-restore ] || fail "the full copy of .env (secrets) was left on the server after the restore was accepted"
# the background jobs (worker, bots, scheduler) start only after the health check AND verify-live; the first start brings up the rest
order "exec -T api python" "up -d --remove-orphans worker" && order "restore verify-live" "up -d --remove-orphans worker" || fail "jobs started before the restored data was verified: $(cat "$LOG")"
grep -m1 "compose up -d" "$LOG" | grep -q "worker\|telegram\|backup" && fail "the first start already contained a job service: $(grep -m1 'compose up -d' "$LOG")"
grep -q "Restore complete" "$T/ok.log" || fail "a committed restore did not say so"
grep -q "RESTORE\|Backup" "$T/out.log" || fail "no summary shown"
grep -q "99 rows" "$T/out.log" && grep -q "1234 database rows" "$T/out.log" || fail "summary lacks live/backup row counts: $(cat "$T/out.log")"
echo "ok  2 good restore: ordered, .env updated, previous copy committed"; reset

# 3 --keep-previous leaves the old copy for a manual decision
run do_restore latest --yes --keep-previous
[ "$RC" = 0 ] && ! called "restore commit" || fail "--keep-previous must not commit"
[ -f var/env.before-restore ] || fail "--keep-previous needs the .env copy for a later --rollback"
echo "ok  3 --keep-previous does not commit"; reset

# 4 engine says: failed after the swap, previous state restored (exit 4) -> services restarted, error status
APPLY_RC=4 run do_restore latest --yes
[ "$RC" = 1 ] && called "compose up -d --remove-orphans" && ! called "restore commit" || fail "exit 4 handling wrong (rc=$RC)"
grep -q "PREVIOUS state was put back" "$T/err.log" || fail "no explanation for exit 4"
echo "ok  4 failure after swap is rolled back by the engine: services restarted"; reset

# 5 engine says: rollback failed too (exit 5) -> services stay stopped, status 2
APPLY_RC=5 run do_restore latest --yes
[ "$RC" = 2 ] && ! called "compose up -d --remove-orphans" || fail "exit 5 must leave the services stopped (rc=$RC)"
echo "ok  5 rollback failure leaves everything stopped"; reset

# 6 refused by apply before any change (exit 2) -> services restarted
APPLY_RC=2 run do_restore latest --yes
[ "$RC" = 1 ] && called "compose up -d --remove-orphans" || fail "apply refusal should restart services (rc=$RC)"
echo "ok  6 apply refusal restarts the services"; reset

# 7 restored system unhealthy -> rollback, old .env back, services started again
READY_RC=1 run do_restore latest --yes
[ "$RC" = 1 ] && called "restore rollback" && ! called "restore commit" || fail "unhealthy restore must roll back (rc=$RC)"
grep -q '^MELORIN_ENCRYPTION_KEY_PREVIOUS=' .env && fail ".env still has the restore's key update after rollback"
echo "ok  7 unhealthy after restore: rolled back, .env restored"; reset

# 8 verify-live fails -> rollback as well
VERIFY_RC=2 run do_restore latest --yes
[ "$RC" = 1 ] && called "restore rollback" || fail "failed verify-live must roll back (rc=$RC)"
echo "ok  8 failed verification: rolled back"; reset

# 9 rollback itself fails -> status 2, services not started afterwards
READY_RC=1 ROLLBACK_RC=1 run do_restore latest --yes
[ "$RC" = 2 ] || fail "failed rollback must return 2 (got $RC)"
echo "ok  9 failed rollback reported"; reset

# 10 without --yes and without a terminal nothing happens; with a wrong confirmation neither
NONINTERACTIVE=1 run do_restore latest
[ "$RC" = 1 ] && ! called "compose stop" || fail "must refuse without --yes when non-interactive"
echo "ok 10 no destructive step without confirmation"; reset

# 11 the identity is required, is handed over on stdin and is never bind-mounted
mv secrets/backup/age-identity.txt "$T/id.txt"
run do_restore latest --yes
[ "$RC" = 1 ] && grep -q "identity" "$T/err.log" && ! called "compose stop" || fail "missing identity must stop before touching anything"
printf 'AGE-SECRET-KEY-1OTHER\n' > "$T/id.txt"
run do_restore latest --yes --identity "$T/id.txt"
[ "$RC" = 0 ] && cmp -s "$T/id.txt" "$T/identity.received" && ! called " -v " || fail "identity not passed on stdin: $(cat "$LOG")"
echo "ok 11 identity required, passed on stdin"; reset

# 12 --from copies the file in, imports it and restores that backup
printf 'bundle' > "$T/offsite.age"
fake_import_name="melorin-20261201T020000Z.mbk.age"
compose_orig="$(declare -f compose)"
eval "base_${compose_orig}"
compose() {
  case "$*" in
    *"cat > "*) echo "compose $*" >> "$LOG"; cat > "$T/incoming"; return 0 ;;
    *"melorin.backup import"*)
      echo "compose $*" >> "$LOG"; cat >/dev/null
      [ -z "${IMPORT_ERR:-}" ] || { echo "error [$IMPORT_ERR]: engine says no" >&2; return 1; }
      echo "$fake_import_name"; return 0 ;;
    *"restore plan"*) [ -z "${PLAN_ERR:-}" ] || { echo "compose $*" >> "$LOG"; cat >/dev/null; echo "error [$PLAN_ERR]: engine says no" >&2; return 1; } ;;
  esac
  base_compose "$@"
}
mv "$T/id.txt" secrets/backup/age-identity.txt
PLAN_LATEST="$PLAN"; PLAN="${PLAN/20261202T020000Z/20261201T020000Z}"   # the plan of an imported file names that file
run do_restore --from "$T/offsite.age" --yes
[ "$RC" = 0 ] && cmp -s "$T/offsite.age" "$T/incoming" && order "cat > " "melorin.backup import" && order "melorin.backup import" "restore plan" \
  && grep -q "restore apply $fake_import_name" "$LOG" || fail "--from flow wrong: $(cat "$LOG")"
echo "ok 12 --from copies, imports then restores"; reset
PLAN="$PLAN_LATEST"

# 13 the engine is killed after it started switching -> rolled back; killed before -> just restarted
APPLY_RC=137 PHASE=swapping run do_restore latest --yes
[ "$RC" = 1 ] && order "restore status" "restore rollback" && order "restore rollback" "compose up -d --remove-orphans" || fail "crash mid-swap (rc=$RC): $(cat "$LOG")"
APPLY_RC=137 PHASE=none run do_restore latest --yes
[ "$RC" = 1 ] && ! called "restore rollback" && called "compose up -d --remove-orphans" || fail "crash before the swap (rc=$RC)"
APPLY_RC=137 PHASE=swapped ROLLBACK_RC=1 run do_restore latest --yes
[ "$RC" = 2 ] && ! called "compose up -d --remove-orphans" || fail "unrepairable crash must keep services stopped (rc=$RC)"
echo "ok 13 unexpected engine death is handled by the state it left"

# 14 --rollback with nothing to undo must not take the system down (it used to stop five services, fail, and leave them stopped)
PHASE=none run do_restore --rollback
[ "$RC" = 1 ] && ! called "compose stop" && ! called "restore rollback" || fail "--rollback with no pending restore stopped something (rc=$RC): $(cat "$LOG")"
grep -q "no restore waiting" "$T/warn.log" || fail "no explanation for the refused --rollback"
STATUS_EMPTY=1 run do_restore --rollback
[ "$RC" = 1 ] && ! called "compose stop" || fail "--rollback with an unreadable state stopped the services (rc=$RC)"
PHASE=weird run do_restore --rollback
[ "$RC" = 1 ] && ! called "compose stop" || fail "--rollback with an unknown phase stopped the services (rc=$RC)"
echo "ok 14 --rollback with nothing pending (or an unreadable state) changes nothing"; reset

# 15 --rollback of a real pending restore: stop -> engine rollback -> .env back -> start; the .env copy is gone afterwards
printf 'MELORIN_ENCRYPTION_KEY=current\nOTHER=1\n' > "$T/env.before"; cp "$T/env.before" var/env.before-restore
printf 'MELORIN_ENCRYPTION_KEY=changed\n' > .env
PHASE=swapped run do_restore --rollback
[ "$RC" = 0 ] && order "compose stop" "restore rollback" && order "restore rollback" "compose up -d --remove-orphans" || fail "--rollback flow wrong (rc=$RC): $(cat "$LOG")"
cmp -s .env "$T/env.before" || fail ".env was not put back by --rollback"
[ ! -f var/env.before-restore ] || fail "the .env copy survived --rollback"
echo "ok 15 --rollback: ordered, .env restored, copy removed"; reset

# 16 --commit removes the .env copy, but only when the engine accepted the commit
cp .env var/env.before-restore
run do_restore --commit
[ "$RC" = 0 ] && [ ! -f var/env.before-restore ] || fail "--commit left the .env copy (rc=$RC)"
cp .env var/env.before-restore
COMMIT_RC=3 run do_restore --commit
[ "$RC" = 3 ] && [ -f var/env.before-restore ] || fail "a failed --commit must keep the copy it may still need (rc=$RC)"
echo "ok 16 --commit drops the .env copy only after the engine accepted it"; reset

# 17 the automatic commit fails -> never claim "Restore complete"; say that the restore is still pending
COMMIT_RC=1 run do_restore latest --yes
[ "$RC" = 0 ] || fail "a healthy restore whose commit failed should not be reported as failed (rc=$RC)"
grep -q "Restore complete" "$T/ok.log" && fail "said 'Restore complete' although the commit failed"
grep -q "still pending" "$T/warn.log" || fail "no warning that the restore is still pending: $(cat "$T/warn.log")"
[ -f var/env.before-restore ] || fail "the copy needed for --rollback was dropped although the restore is still pending"
echo "ok 17 a failed commit is reported as pending, not as complete"; reset

# 18 a bundle may only ask for the two key settings, with plain token values; anything else is refused before .env changes
for bad in $'ENV MELORIN_ENCRYPTION_KEY_PREVIOUS=old1\nENV MELORIN_IMAGE_REGISTRY=evil.example/x' \
           'ENV MELORIN_JWT_SECRET=abc$def' 'ENV MELORIN_JWT_SECRET=a b' 'ENV MELORIN_ENCRYPTION_KEY_PREVIOUS=a,,b' 'ENV OTHER=2' 'ENV =x'; do
  APPLY_ENV="$bad" run do_restore latest --yes
  [ "$RC" = 1 ] && called "restore rollback" && ! called "restore commit" || fail "unsafe .env request was not refused (rc=$RC): $bad"
  cmp -s .env "$T/env.orig" || fail ".env was modified by a refused request: $bad"
  [ ! -f var/env.before-restore ] || fail "a .env copy was left by a refused request"
  grep -q "not allowed" "$T/err.log" || fail "no explanation for the refused .env request: $bad"
  reset
done
APPLY_ENV=$'ENV MELORIN_JWT_SECRET=Ab0_+/=.~-\nENV MELORIN_ENCRYPTION_KEY_PREVIOUS=k1+/=,k2' run do_restore latest --yes
[ "$RC" = 0 ] && grep -q '^MELORIN_JWT_SECRET=Ab0_+/=.~-$' .env && grep -q '^MELORIN_ENCRYPTION_KEY_PREVIOUS=k1+/=,k2$' .env || fail "legitimate key values were refused (rc=$RC): $(cat "$T/err.log")"
echo "ok 18 only MELORIN_JWT_SECRET / MELORIN_ENCRYPTION_KEY_PREVIOUS with plain token values reach .env"; reset

# 19 an unhealthy restore must roll back BEFORE any job service has run on the restored data
READY_RC=1 run do_restore latest --yes
# before the rollback every `up` must name its services and none of them may be a job; a bare `up -d --remove-orphans` starts them all
awk '/restore rollback/ {exit} /compose up -d --remove-orphans *$/ {found=1} /compose up -d/ && /worker|telegram|backup/ {found=1} END {exit found ? 0 : 1}' "$LOG" \
  && fail "a job service may have started on data that never proved healthy: $(cat "$LOG")"
echo "ok 19 jobs never run on unverified restored data"; reset

# 20 a refused or failed apply leaves no .env copy behind (there is nothing to undo)
for rc in 2 4; do APPLY_RC=$rc run do_restore latest --yes; [ ! -f var/env.before-restore ] || fail "apply exit $rc left a copy of .env"; reset; done
echo "ok 20 failed applies leave no .env copy"; reset

# 21 the data is good but the job services never report healthy: keep the way back open, do not commit, do not roll back on our own
JOBS_RC=1 run do_restore latest --yes
[ "$RC" = 3 ] || fail "unhealthy job services must be reported (rc=$RC): $(cat "$T/err.log")"
! called "restore commit" && ! called "restore rollback" || fail "must neither commit nor roll back: $(cat "$LOG")"
grep -q "restore --rollback" "$T/warn.log" || fail "the operator is not told how to undo: $(cat "$T/warn.log")"
[ -f var/env.before-restore ] || fail "the .env copy needed for --rollback was dropped"
grep -q "Restore complete" "$T/ok.log" && fail "said 'Restore complete' although the job services are not healthy"
echo "ok 21 unhealthy job services leave the restore pending"; reset

# 22 the services cannot start: the previous state is restored and the operator sees docker compose's own reason
FRONT_RC=1 run do_restore latest --yes
[ "$RC" = 1 ] && called "restore rollback" && ! called "restore commit" || fail "a failed start must roll back (rc=$RC): $(cat "$LOG")"
grep -q "alertmanager is unhealthy" "$T/warn.log" || fail "the compose error was swallowed: $(cat "$T/warn.log")"
echo "ok 22 a failed service start shows why it failed"; reset
# 23 what was checked and confirmed is what gets restored: `latest` must not be resolved a second time (a backup may finish in between)
run do_restore latest --yes
called "restore apply melorin-20261202T020000Z.mbk.age " || fail "apply did not receive the backup the plan showed: $(grep 'restore apply' "$LOG")"
! called "restore apply latest" || fail "apply resolved 'latest' again"
PLAN_SAVED="$PLAN"; PLAN='{ "unexpected": true }'
run do_restore latest --yes
[ "$RC" = 1 ] && ! called "compose stop" && ! called "restore apply" || fail "a plan that names no backup must change nothing (rc=$RC)"
PLAN="$PLAN_SAVED"
echo "ok 23 exactly the confirmed backup is restored"; reset
# 24 a restore that is still pending keeps its way back: a second one must not stop anything or delete the .env copy it needs to undo
cp .env var/env.before-restore
PRE_PHASE=swapped run do_restore latest --yes
[ "$RC" = 1 ] && ! called "compose stop" && ! called "restore apply" || fail "a second restore ran over a pending one (rc=$RC): $(cat "$LOG")"
[ -f var/env.before-restore ] || fail "the .env copy of the pending restore was destroyed"
grep -q "still pending" "$T/err.log" || fail "no explanation: $(cat "$T/err.log")"
STATUS_EMPTY=1 run do_restore latest --yes
[ "$RC" = 1 ] && ! called "compose stop" || fail "an unreadable restore state must stop nothing (rc=$RC)"
echo "ok 24 a pending restore is never overwritten"; reset

# 25 only one restore at a time: the second one must not touch the services of the first
exec 8>>var/.restore.lock; flock -n 8 || fail "test could not take the lock"
for cmd in "latest --yes" "--rollback" "--commit"; do
  PHASE=swapped run do_restore $cmd
  [ "$RC" = 1 ] && ! called "compose" || fail "'restore $cmd' ran while another restore held the lock (rc=$RC): $(cat "$LOG")"
done
run do_restore --status
called "restore status" || fail "--status must work while a restore runs"
ran() { echo "compose ran $*" >> "$LOG"; return 7; }
run bk_locked ran update
[ "$RC" = 1 ] && ! called "compose ran" || fail "an update ran while a restore held the lock (rc=$RC)"
exec 8>&-
run bk_locked ran update
[ "$RC" = 7 ] && called "compose ran update" || fail "bk_locked must run the command and pass its status on (rc=$RC)"
run do_restore latest --yes
[ "$RC" = 0 ] || fail "the lock was not released (rc=$RC): $(cat "$T/err.log")"
echo "ok 25 concurrent restores are refused before anything happens"; reset
# 26 the signing key setup an installation runs: the container user owns the key, the identity names it, nothing is glued or lost
# shellcheck source=lib/backup_keys.sh
. "$SRC/scripts/lib/backup_keys.sh"
K="$T/keys"; mkdir -p "$K"; printf 'AGE-SECRET-KEY-1TEST' >"$K/age-identity.txt" # no final newline, on purpose
chown() { echo "chown $*" >>"$T/chown.log"; }
BK_IDENTITY_CHANGED=0; bk_ensure_signing_key "$K" || fail "signing key setup failed"
[ "$BK_IDENTITY_CHANGED" = 1 ] || fail "a new verify line was not reported"
grep -q "chown 10001:10001 $K/signing-key.pem" "$T/chown.log" || fail "the signing key was not handed to the container user"
[ "$(stat -c %a "$K/signing-key.pem")" = 400 ] || fail "the signing key is not 0400"
[ "$(head -n1 "$K/age-identity.txt")" = "AGE-SECRET-KEY-1TEST" ] || fail "the private key line was damaged"
BK_IDENTITY_CHANGED=0; bk_ensure_signing_key "$K" || fail "second run failed"
[ "$BK_IDENTITY_CHANGED" = 0 ] && [ "$(grep -c '^# melorin-backup-verify-key: ' "$K/age-identity.txt")" = 1 ] || fail "not idempotent"
rm -f "$K/signing-key.pem"; bk_ensure_signing_key "$K" || fail "a new key after a lost one failed"
[ "$(grep -c '^# melorin-backup-verify-key: ' "$K/age-identity.txt")" = 2 ] || fail "the old verify line must be kept and the new one added"
echo "ok 26 the signing key belongs to the container user and the identity names every key"
# 27 `docker compose run` without the key file leaves an empty directory in its place: the setup must repair that, not trust it
rm -f "$K/signing-key.pem"; mkdir "$K/signing-key.pem"
bk_ensure_signing_key "$K" || fail "a directory in place of the key was not repaired"
[ -f "$K/signing-key.pem" ] && [ -s "$K/signing-key.pem" ] || fail "no key file after the repair"
unset -f chown
echo "ok 27 a directory docker left in place of the key is replaced by a key"
# 28 a relative path means what the operator saw: melorin.sh moves into the install folder, so paths are taken from where it was started
CALLER="$T/caller"; mkdir -p "$CALLER"
# shellcheck disable=SC2034  # read by the sourced bk_path
ORIG_PWD="$CALLER"
# shellcheck disable=SC2088  # the literal tilde is the input under test
[ "$(bk_path /abs/x)" = /abs/x ] && [ "$(bk_path x/y.age)" = "$CALLER/x/y.age" ] && [ -z "$(bk_path "")" ] \
  && [ "$(HOME=/home/op bk_path '~/k.txt')" = /home/op/k.txt ] || fail "bk_path does not resolve paths as documented"
printf 'bundle' > "$CALLER/rel.age"; printf 'AGE-SECRET-KEY-1CALLER\n' > "$CALLER/id.txt"
rm -f "$T/incoming" "$T/identity.received"
run do_restore --from rel.age --identity id.txt --yes
[ "$RC" = 0 ] && cmp -s "$CALLER/rel.age" "$T/incoming" && cmp -s "$CALLER/id.txt" "$T/identity.received" \
  || fail "relative --from/--identity were not taken from the caller's folder: $(cat "$LOG" "$T/err.log")"
reset
rm -f "$T/incoming"; run do_restore "$CALLER/rel.age" --yes
[ "$RC" = 0 ] && cmp -s "$CALLER/rel.age" "$T/incoming" || fail "a bare path should mean --from: $(cat "$LOG" "$T/err.log")"
reset
run do_restore --from nothere.age --yes
[ "$RC" = 1 ] && grep -q "File not found: $CALLER/nothere.age" "$T/err.log" && ! called "compose up" && ! called "compose stop" \
  || fail "a missing --from file must stop first and say where it looked: $(cat "$T/err.log" "$LOG")"
echo "ok 28 relative paths are taken from the folder the operator stood in; a missing file stops before anything starts"; reset
# 29 `melorin backup download NAME` saves where the operator stands, not into the install folder
rm -f "$CALLER"/melorin-20261201T020000Z.mbk.age*
run bk_download melorin-20261201T020000Z.mbk.age
[ -f "$CALLER/melorin-20261201T020000Z.mbk.age" ] && [ ! -e "$APP_DIR/melorin-20261201T020000Z.mbk.age" ] \
  || fail "the download landed in the wrong folder: $(ls "$CALLER" "$APP_DIR")"
echo "ok 29 backup download without a folder saves into the operator's current folder"; reset
# 30 the menu understands a name, a bare file name in the operator's folder, and tells a missing path from a missing name
rm -f "$T/incoming"; ASSUME_YES=1 run bk_menu_restore < <(printf 'rel.age\n\n')
[ "$RC" = 0 ] && cmp -s "$CALLER/rel.age" "$T/incoming" || fail "menu: a file in the operator's folder was not used: $(cat "$LOG" "$T/err.log")"
reset
run bk_menu_restore <<<"missing/rel.age"
grep -q "File not found: $CALLER/missing/rel.age" "$T/err.log" && ! called "compose up" || fail "menu: a missing path must say so: $(cat "$T/err.log")"
reset
ASSUME_YES=1 run bk_menu_restore < <(printf '\n\n')
called "restore apply" || fail "menu: Enter must restore the latest backup: $(cat "$LOG")"
echo "ok 30 the restore menu: file in the current folder, missing path reported, Enter = latest"; reset
# 30b the menu asks for the key: another server's key file (relative to the operator's folder) reaches the engine
rm -f "$T/identity.received"; ASSUME_YES=1 run bk_menu_restore < <(printf 'rel.age\nid.txt\n')
[ "$RC" = 0 ] && cmp -s "$CALLER/id.txt" "$T/identity.received" || fail "menu: the given key file was not used: $(cat "$LOG" "$T/err.log")"
reset
ASSUME_YES=1 run bk_menu_restore < <(printf 'rel.age\nnokey.txt\n')
[ "$RC" = 1 ] && grep -q "not found: $CALLER/nokey.txt" "$T/err.log" && ! called "compose up" && ! called "compose stop" \
  || fail "menu: a missing key file must stop first and say where it looked: $(cat "$T/err.log")"
reset
ASSUME_YES=1 run bk_menu_restore <<<"rel.age"
! called "compose up" || fail "menu: end of input at the key question must cancel"
echo "ok 30b the restore menu asks which key and uses it"; reset
# 30c a key that cannot open the bundle is explained: it is another server's backup, or a key without the verify line
IMPORT_ERR=identity_mismatch run do_restore --from rel.age --yes
[ "$RC" = 1 ] && grep -q "ANOTHER server" "$T/err.log" && grep -q "identity_mismatch" "$T/out.log" && ! called "compose stop" \
  || fail "no explanation for a wrong key on --from: $(cat "$T/err.log" "$T/out.log")"
PLAN_ERR=identity_mismatch run do_restore latest --yes
[ "$RC" = 1 ] && grep -q "ANOTHER server" "$T/err.log" && ! called "compose stop" || fail "no explanation for a wrong key at the plan"
IMPORT_ERR=bundle_unauthentic run do_restore --from rel.age --yes
grep -q "melorin-backup-verify-key" "$T/err.log" && grep -q "do not restore" "$T/err.log" || fail "no explanation for an untrusted signature"
IMPORT_ERR=disk_full run do_restore --from rel.age --yes
[ "$RC" = 1 ] && ! grep -q "ANOTHER server\|verify-key" "$T/err.log" && grep -q "disk_full" "$T/out.log" || fail "another failure must not be blamed on the key"
echo "ok 30c a wrong or incomplete key is explained, other failures are not blamed on it"; reset
# 31 the key guide: where the key is, its sha256, the exact scp line for THIS server (address and port the operator used) - never the secret
rm -f var/backup-key-saved; printf 'AGE-SECRET-KEY-1GUIDE\n' > secrets/backup/age-identity.txt
SHA="$(sha256sum secrets/backup/age-identity.txt | awk '{print $1}')"
SSH_CONNECTION="203.0.113.5 50000 198.51.100.7 2222" run bk_key
grep -q "$SHA" "$T/out.log" && grep -q "scp -P 2222 root@198.51.100.7:$APP_DIR/secrets/backup/age-identity.txt" "$T/out.log" \
  && grep -q "Not confirmed yet" "$T/warn.log" || fail "the key guide is incomplete: $(cat "$T/out.log" "$T/warn.log")"
grep -q "AGE-SECRET-KEY" "$T/out.log" "$T/warn.log" "$T/ok.log" && fail "the guide printed the secret key"
SSH_CONNECTION="203.0.113.5 50000 198.51.100.7 22" run bk_key
grep -q "scp root@198.51.100.7:" "$T/out.log" && ! grep -q -- "-P 22" "$T/out.log" || fail "the default SSH port must not add -P"
SSH_CONNECTION="203.0.113.5 50000 2001:db8::7 22" run bk_key
grep -q "scp root@\[2001:db8::7\]:" "$T/out.log" || fail "an IPv6 address must be bracketed for scp"
echo "ok 31 the key guide shows path, sha256 and the exact scp command, and never the key itself"; reset
# 32 `saved`: recorded only when the start of the sha256 is given; nothing else is accepted
[ "$(bk_key_state)" = unconfirmed ] || fail "a key nobody confirmed must be unconfirmed"
run bk_key saved <<<"deadbeef"
[ "$RC" = 1 ] && [ ! -f var/backup-key-saved ] || fail "a wrong sha256 must record nothing"
run bk_key saved <<<"${SHA:0:7}"
[ "$RC" = 1 ] && [ ! -f var/backup-key-saved ] || fail "fewer than 8 characters must not be accepted"
run bk_key saved <<<"$(printf '%s' "${SHA:0:8}" | tr a-f A-F)"
[ "$RC" = 0 ] && [ "$(bk_key_state)" = saved ] || fail "the right prefix (any case) must be accepted: $(cat "$T/err.log")"
rm -f var/backup-key-saved; NONINTERACTIVE=1 run bk_key saved
[ "$RC" = 2 ] && [ ! -f var/backup-key-saved ] || fail "non-interactive use needs the sha256 on the command line"
run bk_key saved "${SHA:0:12}"
[ "$RC" = 0 ] && [ "$(bk_key_state)" = saved ] && ! grep -q "AGE-SECRET-KEY" var/backup-key-saved || fail "the marker must hold the sha256 only"
echo >> secrets/backup/age-identity.txt      # the key file changes (a new signing key line, say): the old confirmation no longer counts
[ "$(bk_key_state)" = stale ] || fail "a changed key file must make the confirmation stale"
echo "ok 32 a copy is confirmed only by its sha256, and a changed key file asks for a new copy"; reset
# 33 `show` prints the key only on a terminal and only after a yes
printf 'AGE-SECRET-KEY-1GUIDE\n' > secrets/backup/age-identity.txt
run bk_key show
[ "$RC" = 1 ] && ! grep -q "AGE-SECRET-KEY" "$T/out.log" "$T/warn.log" || fail "show must refuse without a terminal"
real_tty="$(declare -f bk_is_tty)"; bk_is_tty() { return 0; }
run bk_key show <<<"n"
! grep -q "AGE-SECRET-KEY" "$T/out.log" || fail "a declined show printed the key"
run bk_key show <<<"y"
[ "$RC" = 0 ] && grep -q "AGE-SECRET-KEY-1GUIDE" "$T/out.log" || fail "show did not print the key after a yes"
eval "$real_tty"
echo "ok 33 show needs a terminal and a yes"; reset
# 34 `remove` takes the key off the server only after a confirmed copy and the typed fingerprint; the state is remembered
SHA="$(sha256sum secrets/backup/age-identity.txt | awk '{print $1}')"
rm -f var/backup-key-saved; run bk_key remove <<<"${SHA:0:8}"
[ "$RC" = 1 ] && [ -s secrets/backup/age-identity.txt ] || fail "an unconfirmed key must not be removable"
run bk_key saved "${SHA:0:8}"
for wrong in "no" "REMOVE" "" "deadbeef" "${SHA:0:7}"; do
  run bk_key remove <<<"$wrong"
  [ -s secrets/backup/age-identity.txt ] || fail "a cancelled remove ($wrong) deleted the key"
done
NONINTERACTIVE=1 run bk_key remove
[ "$RC" = 1 ] && [ -s secrets/backup/age-identity.txt ] || fail "remove needs a terminal"
cp secrets/backup/age-identity.txt "$T/key.copy"
run bk_key remove <<<"${SHA:0:8}"
[ "$RC" = 0 ] && [ ! -e secrets/backup/age-identity.txt ] && [ "$(bk_key_state)" = removed ] || fail "remove did not remove: $(cat "$T/err.log")"
grep -q "^sha256=$SHA$" var/backup-key-saved && grep -q "^removed_at=" var/backup-key-saved || fail "the marker must remember what was removed and when"
SSH_CONNECTION="" run bk_key
grep -q "NOT on this server" "$T/out.log" && grep -q -- "--identity" "$T/out.log" || fail "the guide must say how to restore without the key on the server"
cp "$T/key.copy" secrets/backup/age-identity.txt      # the confirmed copy put back: the same bytes are still the confirmed ones
[ "$(bk_key_state)" = saved ] || fail "the same key put back must still count as confirmed, got $(bk_key_state)"
printf 'AGE-SECRET-KEY-1BACK\n' > secrets/backup/age-identity.txt     # another file: must be confirmed before it can be removed
[ "$(bk_key_state)" = stale ] || fail "a different key put back after a removal must be confirmed again"
echo "ok 34 remove only after a confirmed copy and its typed fingerprint, and the state is remembered"; reset
# 34b the menu reaches the key actions without typing a command
rm -f var/backup-key-saved; printf 'AGE-SECRET-KEY-1M\n' > secrets/backup/age-identity.txt
SHA="$(sha256sum secrets/backup/age-identity.txt | awk '{print $1}')"
run bk_key_menu < <(printf 's\n%s\n' "${SHA:0:8}")
[ "$(bk_key_state)" = saved ] || fail "menu: 's' did not record the copy: $(cat "$T/err.log")"
run bk_key_menu <<<""
[ "$RC" = 0 ] && [ -s secrets/backup/age-identity.txt ] || fail "menu: Enter must go back and change nothing"
grep -q "AGE-SECRET-KEY" "$T/out.log" && fail "menu: Enter printed the key"
echo "ok 34b the key menu confirms a copy; Enter changes nothing"; reset
# 35 `melorin status` words every state
rm -f var/backup-key-saved; printf 'AGE-SECRET-KEY-1S\n' > secrets/backup/age-identity.txt
run bk_key_status_line; grep -q "NOT yet confirmed" "$T/warn.log" || fail "status: unconfirmed"
SHA="$(sha256sum secrets/backup/age-identity.txt | awk '{print $1}')"; bk_key_mark_write "$SHA" "2026-12-21T10:00:00Z"
run bk_key_status_line; grep -q "confirmed on 2026-12-21" "$T/out.log" || fail "status: saved"
echo x >> secrets/backup/age-identity.txt
run bk_key_status_line; grep -q "copy it again" "$T/warn.log" || fail "status: stale"
rm -f secrets/backup/age-identity.txt; run bk_key_status_line; grep -q "Backup key missing" "$T/warn.log" || fail "status: missing"
bk_key_mark_write "$SHA" "2026-12-21T10:00:00Z" "2026-12-22T10:00:00Z"
run bk_key_status_line; grep -q "not on this server (removed on purpose on 2026-12-22)" "$T/out.log" || fail "status: removed"
echo "ok 35 status says what is true in each of the five states"; reset
# 36 `backup now` reminds until the copy is confirmed, then stays quiet
rm -f var/backup-key-saved; printf 'AGE-SECRET-KEY-1R\n' > secrets/backup/age-identity.txt
run do_backup now
[ "$RC" = 0 ] && grep -q "melorin backup key" "$T/warn.log" || fail "no reminder after a backup with an unconfirmed key: $(cat "$T/warn.log")"
SHA="$(sha256sum secrets/backup/age-identity.txt | awk '{print $1}')"; bk_key_mark_write "$SHA" "2026-12-21T10:00:00Z"
run do_backup now
[ "$RC" = 0 ] && [ ! -s "$T/warn.log" ] || fail "a confirmed key must not be nagged about: $(cat "$T/warn.log")"
echo "ok 36 a backup reminds about the key until the copy is confirmed"; reset
# 37.. the domains: the backup remembers the domains of the server it came from; this server's stay unless the backup's are chosen AND can work
plan_domains() { # plan_domains ACTION BACKUP_DOMAIN SERVER_DOMAIN BACKUP_ADMIN SERVER_ADMIN: the plan as `restore plan` prints it, with the domain fields
  printf '%s' "$PLAN" | sed '$d' | sed '$s/$/,/'
  printf '  "domain_action": "%s",\n  "backup_domain": "%s",\n  "server_domain": "%s",\n  "backup_admin_domain": "%s",\n  "server_admin_domain": "%s"\n}\n' "$1" "$2" "$3" "$4" "$5"
}
DIFF_PLAN="$(plan_domains keep old.example.com new.example.com admin.old.example.com admin.new.example.com)"
BACKUP_ENV=$'ENV MELORIN_DOMAIN=old.example.com\nENV MELORIN_ADMIN_DOMAIN=admin.old.example.com'
domains_untouched() { [ "$(env_get MELORIN_DOMAIN)" = new.example.com ] && [ "$(env_get MELORIN_ADMIN_DOMAIN)" = admin.new.example.com ] && [ "$(env_get MELORIN_STORE_WEB_URL)" = https://new.example.com ]; }

base_env; cp .env "$T/env.orig"
# 37 equal domains: one line, no question, and the engine is not asked for anything
PLAN_OVERRIDE="$(plan_domains same new.example.com new.example.com admin.new.example.com admin.new.example.com)" run do_restore latest <<<"RESTORE"
[ "$RC" = 0 ] || fail "equal domains: restore returned $RC: $(cat "$T/err.log")"
grep -q "the same as this server's" "$T/out.log" || fail "equal domains: no line saying so"
grep -q "Which domains" "$T/out.log" && fail "equal domains: a question was asked"
called "restore apply.*--domain backup" && fail "equal domains: the engine was asked for the backup's domains"
domains_untouched || fail "equal domains: .env changed"
echo "ok 37 equal domains: no question, nothing changes"; reset

# 37b an older backup (no domain recorded) and a plan without any domain field: nothing shown, nothing asked
run do_restore latest <<<"RESTORE"
[ "$RC" = 0 ] && ! grep -q "Domains" "$T/out.log" || fail "no domain in the plan: something about domains was printed: $(cat "$T/out.log")"
PLAN_OVERRIDE="$(plan_domains unknown '' new.example.com '' admin.new.example.com)" run do_restore latest <<<"RESTORE"
[ "$RC" = 0 ] && ! grep -q "Domains" "$T/out.log" && domains_untouched || fail "backup without domains: not silent or .env changed"
echo "ok 37b a backup that records no domain asks nothing and leaves this server's"; reset
# 37c asking for the backup's domains when it has none is answered, not silently ignored
PLAN_OVERRIDE="$(plan_domains unknown '' new.example.com '' admin.new.example.com)" run do_restore latest --yes --domain backup
[ "$RC" = 0 ] && domains_untouched && grep -q "nothing to compare" "$T/warn.log" || fail "--domain backup without a recorded domain was silent (rc=$RC)"
echo "ok 37c --domain backup with nothing to compare says so"; reset

# 38 different domains, --yes: this server's stay, both are shown with their DNS state, no question
PLAN_OVERRIDE="$DIFF_PLAN" DNS_OLD=203.0.113.5 run do_restore latest --yes
[ "$RC" = 0 ] || fail "different domains with --yes: rc=$RC: $(cat "$T/err.log")"
grep -q "Which domains" "$T/out.log" && fail "--yes asked which domains"
grep -q "old.example.com" "$T/out.log" && grep -q "new.example.com" "$T/out.log" && grep -q "points to this server" "$T/out.log" || fail "both domains and their DNS were not shown: $(cat "$T/out.log")"
grep -q "after the restore: this server's" "$T/out.log" || fail "--yes did not keep this server's domains"
called "restore apply.*--domain backup" && fail "--yes asked the engine for the backup's domains"
domains_untouched || fail ".env changed although this server's domains were kept"
echo "ok 38 different domains + --yes: this server's stay, nothing is asked"; reset

# 39 different domains, the backup's point here, a person is there: asked; 2 takes the backup's and everything that follows from them
PLAN_OVERRIDE="$DIFF_PLAN" DNS_OLD=203.0.113.5 APPLY_ENV="$BACKUP_ENV" run do_restore latest <<<$'2\nRESTORE'
[ "$RC" = 0 ] || fail "choosing the backup's domains: rc=$RC: $(cat "$T/err.log")"
grep -q "Which domains" "$T/out.log" || fail "no question although both choices work"
called "restore apply.*--domain backup" || fail "the engine was not asked for the backup's domains: $(grep 'restore apply' "$LOG")"
[ "$(env_get MELORIN_DOMAIN)" = old.example.com ] && [ "$(env_get MELORIN_ADMIN_DOMAIN)" = admin.old.example.com ] || fail "the domains were not written"
[ "$(env_get MELORIN_STORE_WEB_URL)" = https://old.example.com ] && [ "$(env_get MELORIN_PUBLIC_API_URL)" = https://old.example.com ] || fail "the store URLs do not follow the store domain"
[ "$(env_get MELORIN_CORS_ORIGINS)" = '["https://old.example.com","https://admin.old.example.com"]' ] || fail "CORS does not follow the domains: $(env_get MELORIN_CORS_ORIGINS)"
[ ! -f var/env.before-restore ] || fail "the .env copy was left behind"
echo "ok 39 the backup's domains chosen: .env, the store URLs and CORS follow"; reset
PLAN_OVERRIDE="$DIFF_PLAN" DNS_OLD=203.0.113.5 run do_restore latest <<<$'\nRESTORE'
[ "$RC" = 0 ] && ! called "restore apply.*--domain backup" && domains_untouched || fail "Enter (the default) did not keep this server's domains"
echo "ok 39b Enter keeps this server's domains"; reset

# 40 the backup's domains do not point here: not offered, explained, this server's stay
PLAN_OVERRIDE="$DIFF_PLAN" run do_restore latest <<<"RESTORE"
[ "$RC" = 0 ] || fail "backup domains not pointing here: rc=$RC: $(cat "$T/err.log")"
grep -q "Which domains" "$T/out.log" && fail "the backup's domains were offered although they do not point here"
grep -q "points to 198.51.100.7 (this server is 203.0.113.5)" "$T/out.log" || fail "the other address was not shown: $(cat "$T/out.log")"
grep -q "Edit .env" "$T/out.log" || fail "no hint how to change the domains later"
domains_untouched && ! called "restore apply.*--domain backup" || fail "this server's domains must stay"
DNS_OLD='' PLAN_OVERRIDE="$DIFF_PLAN" run do_restore latest --yes
grep -q "does not resolve" "$T/out.log" || fail "a name that does not resolve was not said so"
echo "ok 40 domains that do not point here are shown with why, not offered, and this server's stay"; reset

# 41 an explicit --domain backup that cannot work is refused before anything is stopped; --skip-dns-check allows it
PLAN_OVERRIDE="$DIFF_PLAN" run do_restore latest --yes --domain backup
[ "$RC" = 1 ] && ! called "compose stop" && ! called "restore apply" || fail "--domain backup with domains that do not point here was not refused (rc=$RC)"
grep -q "skip-dns-check" "$T/err.log" || fail "the refusal does not say what to do"
cmp -s .env "$T/env.orig" || fail ".env changed by a refused restore"
reset
PLAN_OVERRIDE="$DIFF_PLAN" APPLY_ENV="$BACKUP_ENV" run do_restore latest --yes --domain backup --skip-dns-check
[ "$RC" = 0 ] && called "restore apply.*--domain backup" && [ "$(env_get MELORIN_DOMAIN)" = old.example.com ] || fail "--skip-dns-check did not allow it (rc=$RC): $(cat "$T/err.log")"
[ "$(grep 'restore apply' "$LOG" | grep -o -- '--domain backup' | wc -l)" = 1 ] || fail "the engine was given --domain more than once: $(grep 'restore apply' "$LOG")"
echo "ok 41 --domain backup needs DNS pointing here, or --skip-dns-check"; reset

# 42 --domain keep is never asked about; a wrong value is refused
PLAN_OVERRIDE="$DIFF_PLAN" DNS_OLD=203.0.113.5 run do_restore latest --domain keep <<<"RESTORE"
[ "$RC" = 0 ] && ! grep -q "Which domains" "$T/out.log" && domains_untouched || fail "--domain keep asked or changed something"
reset
run do_restore latest --yes --domain both
[ "$RC" = 2 ] && ! called "compose" && grep -q "keep" "$T/err.log" || fail "an unknown --domain value was not refused (rc=$RC)"
echo "ok 42 --domain keep asks nothing; an unknown value is refused"; reset

# 43 this server's own address cannot be found: nothing can be compared, so the backup's are not offered unless the check is waived
SIP='' PLAN_OVERRIDE="$DIFF_PLAN" DNS_OLD=203.0.113.5 run do_restore latest <<<"RESTORE"
[ "$RC" = 0 ] && grep -q "could not check" "$T/out.log" && ! grep -q "Which domains" "$T/out.log" && domains_untouched || fail "unknown own address: not handled (rc=$RC): $(cat "$T/out.log")"
echo "ok 43 without a known address of this server the backup's domains are not offered"; reset

# 44 only the admin domain differs: only it is shown and written; the store's URLs stay
PLAN_OVERRIDE="$(plan_domains keep new.example.com new.example.com admin.old.example.com admin.new.example.com)" DNS_OLD=203.0.113.5 \
  APPLY_ENV='ENV MELORIN_ADMIN_DOMAIN=admin.old.example.com' run do_restore latest <<<$'2\nRESTORE'
[ "$RC" = 0 ] && [ "$(env_get MELORIN_ADMIN_DOMAIN)" = admin.old.example.com ] && [ "$(env_get MELORIN_DOMAIN)" = new.example.com ] || fail "only the admin domain should change (rc=$RC)"
[ "$(env_get MELORIN_STORE_WEB_URL)" = https://new.example.com ] || fail "the store URLs changed although the store domain did not"
[ "$(env_get MELORIN_CORS_ORIGINS)" = '["https://new.example.com","https://admin.old.example.com"]' ] || fail "CORS does not follow the admin domain: $(env_get MELORIN_CORS_ORIGINS)"
grep -q "store " "$T/out.log" && fail "the store row was shown although it does not differ"
echo "ok 44 only the name that differs is shown and written"; reset

# 45 a domain from a bundle is only ever a plain domain name
for bad in 'ENV MELORIN_DOMAIN=evil.example.com/x' 'ENV MELORIN_DOMAIN=a b.example.com' 'ENV MELORIN_ADMIN_DOMAIN=localhost' 'ENV MELORIN_DOMAIN=Evil.Example.com' 'ENV MELORIN_DOMAIN=x.example.com:8080'; do
  APPLY_ENV="$bad" run do_restore latest --yes
  [ "$RC" = 1 ] && called "restore rollback" && cmp -s .env "$T/env.orig" || fail "an unsafe domain was not refused before .env changed (rc=$RC): $bad"
  grep -q "not allowed" "$T/err.log" || fail "no explanation for the refused domain: $bad"
  reset
done
echo "ok 45 a domain that is not a plain domain name never reaches .env"; reset

# 46 an unhealthy restore with the backup's domains puts the old domains back with the rest of .env
PLAN_OVERRIDE="$DIFF_PLAN" DNS_OLD=203.0.113.5 APPLY_ENV="$BACKUP_ENV" READY_RC=1 run do_restore latest <<<$'2\nRESTORE'
[ "$RC" = 1 ] && called "restore rollback" || fail "an unhealthy restore was not rolled back (rc=$RC)"
cmp -s .env "$T/env.orig" || fail "the domains (and the URLs that follow) were not put back by the rollback"
echo "ok 46 a rollback puts the domains back"; reset

# ---- start paused (lib/backup_pause.sh): the panel answers, the bots and the background jobs wait for `melorin resume`
JOBS_UP='compose up -d.*\(worker\|telegram_main\|telegram_reseller\|backup\)'   # any start that names a job service

# 47 restore --start-paused: verified, the jobs never start, the restore stays pending, the system is marked paused
run do_restore latest --yes --start-paused
[ "$RC" = 0 ] || fail "paused restore returned $RC: $(cat "$T/err.log")"
order "compose stop" "restore apply" && order "restore apply" "up -d --remove-orphans postgres" && order "up -d --remove-orphans postgres" "restore verify-live" || fail "wrong order: $(cat "$LOG")"
called "$JOBS_UP" && fail "a job service was started although the restore was paused: $(grep "$JOBS_UP" "$LOG")"
called "restore commit" && fail "a paused restore must stay pending (the previous data is the way back)"
[ -f var/paused ] && grep -q '^paused_at=' var/paused && grep -q '^reason=restore$' var/paused || fail "the system was not marked paused: $(cat var/paused 2>/dev/null)"
[ -f var/env.before-restore ] || fail "a pending restore needs the .env copy for a later rollback"
grep -q '^MELORIN_ENCRYPTION_KEY_PREVIOUS=old1,old2$' .env || fail "the engine's .env update was not applied"
grep -q "PAUSED" "$T/ok.log" && grep -q "melorin resume" "$T/info.log" && grep -q "restore --rollback" "$T/info.log" || fail "the operator was not told how to go on: $(cat "$T/ok.log" "$T/info.log")"
grep -q "Restore complete" "$T/ok.log" && fail "a paused restore said it was complete"
echo "ok 47 --start-paused: verified, jobs down, restore pending, marked paused"; reset

# 48 while paused, nothing starts a job by a side door; unpaused, everything starts as before
: > var/paused
run bk_up_all --remove-orphans
called "compose up -d --remove-orphans postgres redis api caddy" && ! called "$JOBS_UP" || fail "paused: bk_up_all started more than the front services: $(cat "$LOG")"
run bk_up_all --force-recreate
called "compose up -d --force-recreate postgres redis api caddy" && ! called "$JOBS_UP" || fail "paused: a recreate started a job: $(cat "$LOG")"
run bk_writers_start
! called "$JOBS_UP" || fail "paused: the start after a failed restore started a job"
rm -f var/paused
run bk_up_all --remove-orphans
[ "$(cat "$LOG")" = "compose up -d --remove-orphans" ] || fail "not paused: bk_up_all must be a plain compose up: $(cat "$LOG")"
echo "ok 48 a paused system stays paused through up / recreate / the start after a failed restore"; reset

# 49 restart: everything that is meant to run; a job only by resuming
: > var/paused
run bk_restart
called "compose restart postgres redis api caddy" && ! called "restart.* worker" || fail "paused: restart touched a job: $(cat "$LOG")"
run bk_restart worker
[ "$RC" = 1 ] && ! called "compose restart" && grep -q "melorin resume" "$T/warn.log" || fail "paused: a job was restarted by name (rc=$RC)"
run bk_restart api
[ "$RC" = 0 ] && called "compose restart api" || fail "paused: a front service could not be restarted"
rm -f var/paused
run bk_restart worker
called "compose restart worker" || fail "not paused: restarting a job by name must work"
run bk_restart
[ "$(cat "$LOG")" = "compose restart" ] || fail "not paused: bk_restart must be a plain compose restart: $(cat "$LOG")"
echo "ok 49 restart respects the pause and is unchanged otherwise"; reset

# 50 a paused restore that fails is rolled back or refused like any other, and leaves no pause mark
READY_RC=1 run do_restore latest --yes --start-paused
[ "$RC" = 1 ] && called "restore rollback" && [ ! -f var/paused ] || fail "an unhealthy paused restore must roll back without a mark (rc=$RC)"
called "compose up -d --remove-orphans$" || fail "the previous system was not started again after the rollback"
reset
APPLY_RC=2 run do_restore latest --yes --start-paused
[ "$RC" = 1 ] && [ ! -f var/paused ] && called "compose up -d --remove-orphans$" || fail "a refused paused restore must restart everything and leave no mark (rc=$RC)"
echo "ok 50 a failed paused restore leaves no pause mark and brings the previous system back"; reset

# 51 resume: jobs start after the core answers, the pending restore is accepted, the mark goes
: > var/paused; cp .env var/env.before-restore; PHASE=swapped
run do_resume --yes
[ "$RC" = 0 ] || fail "resume returned $RC: $(cat "$T/err.log")"
order "exec -T api python" "up -d --remove-orphans worker" && order "up -d --remove-orphans worker" "restore commit" || fail "resume: wrong order: $(cat "$LOG")"
called "up -d --remove-orphans worker telegram_main telegram_reseller backup" || fail "resume did not start all four job services: $(grep 'up -d' "$LOG")"
[ ! -f var/paused ] && [ ! -f var/env.before-restore ] || fail "resume left the pause mark or the .env copy behind"
grep -q "Resumed" "$T/ok.log" && grep -q "accepted" "$T/ok.log" || fail "resume did not say what it did: $(cat "$T/ok.log")"
echo "ok 51 resume starts the jobs, accepts the pending restore, clears the mark"; reset

# 52 resume --keep-previous / a person who says no / no terminal: the restore stays pending
for how in keep no tty; do
  : > var/paused; cp .env var/env.before-restore; PHASE=swapped
  case "$how" in
    keep) run do_resume --keep-previous ;;
    no) run do_resume <<<"n" ;;
    tty) NONINTERACTIVE=1 run do_resume ;;
  esac
  [ "$RC" = 0 ] && called "up -d --remove-orphans worker" && ! called "restore commit" && [ ! -f var/paused ] && [ -f var/env.before-restore ] || fail "resume ($how) must start the jobs and keep the restore pending (rc=$RC)"
  grep -q "restore --commit" "$T/info.log" || fail "resume ($how) did not say how to accept the restore later"
  reset
done
echo "ok 52 resume keeps the way back unless it is accepted on purpose"; reset

# 53 resume with nothing pending (already accepted) just starts the jobs; not paused: nothing to do
: > var/paused; PHASE=none
run do_resume --yes
[ "$RC" = 0 ] && called "up -d --remove-orphans worker" && ! called "restore commit" && [ ! -f var/paused ] || fail "resume without a pending restore (rc=$RC)"
run do_resume --yes
[ "$RC" = 0 ] && [ ! -s "$LOG" ] && grep -q "not paused" "$T/info.log" || fail "resume on a system that is not paused must change nothing: $(cat "$LOG")"
echo "ok 53 resume: nothing pending -> only starts; not paused -> does nothing"; reset

# 54 resume refuses when the core is down, or a restore is half done; a failed start keeps the mark
: > var/paused; PHASE=swapped; READY_RC=1
run do_resume --yes
[ "$RC" = 1 ] && ! called "up -d --remove-orphans worker" && [ -f var/paused ] || fail "resume with the core down must start nothing and keep the mark (rc=$RC)"
reset; : > var/paused; PHASE=swapping
run do_resume --yes
[ "$RC" = 1 ] && ! called "up -d --remove-orphans worker" && [ -f var/paused ] || fail "resume during a half-done restore must refuse (rc=$RC)"
reset; : > var/paused; PHASE=swapped; JOBSTART_RC=1
run do_resume --yes
[ "$RC" = 1 ] && [ -f var/paused ] && ! called "restore commit" || fail "resume whose start failed must keep the mark and not accept the restore (rc=$RC)"
reset; : > var/paused; PHASE=swapped; JOBS_RC=1
run do_resume --yes
[ "$RC" = 3 ] && [ ! -f var/paused ] && ! called "restore commit" || fail "started but not healthy: the restore must stay pending (rc=$RC)"
echo "ok 54 resume refuses or holds back the commit whenever health is not proven"; reset

# 55 a rollback ends the pause (the previous data has its own bots and jobs); a normal restore clears an old mark
: > var/paused; PHASE=swapped; cp .env var/env.before-restore
run do_restore --rollback
[ "$RC" = 0 ] && [ ! -f var/paused ] && [ "$(tail -n1 "$LOG")" = "compose up -d --remove-orphans" ] || fail "a rollback must clear the mark and start everything (rc=$RC): $(tail -n3 "$LOG")"
reset; : > var/paused
run do_restore latest --yes
[ "$RC" = 0 ] && [ ! -f var/paused ] && called "up -d --remove-orphans worker" || fail "a normal restore did not clear an old pause mark (rc=$RC)"
echo "ok 55 rollback ends the pause; a normal restore clears an old mark"; reset

# 56 the banner of `melorin status`
run bk_pause_banner
[ ! -s "$T/out.log" ] || fail "not paused: the banner must be silent: $(cat "$T/out.log")"
: > var/paused; bk_pause_mark restore
run bk_pause_banner
grep -q "PAUSED" "$T/out.log" && grep -q "melorin resume" "$T/out.log" && grep -q "since 20" "$T/out.log" || fail "paused: banner lacks the state or the way out: $(cat "$T/out.log")"
RUNNING_JOBS="telegram_main" run bk_pause_banner
grep -q "running: telegram_main" "$T/warn.log" || fail "paused but a job runs: not reported: $(cat "$T/warn.log")"
echo "ok 56 status banner: silent normally, loud when paused, honest when the mark and the containers disagree"; reset

# ---- melorin domain set (lib/domain_cmd.sh): the menu's domain change without the menu, DNS checked BEFORE anything is written
ds() { run do_domain set "$@"; }

# 57 a domain that points here: written with the URLs and CORS that follow, then the services are recreated
DNS_OLD=203.0.113.5 ds --store old.example.com --yes
[ "$RC" = 0 ] || fail "domain set returned $RC: $(cat "$T/err.log")"
[ "$(env_get MELORIN_DOMAIN)" = old.example.com ] && [ "$(env_get MELORIN_STORE_WEB_URL)" = https://old.example.com ] && [ "$(env_get MELORIN_PUBLIC_API_URL)" = https://old.example.com ] || fail "the store domain and its URLs were not written"
[ "$(env_get MELORIN_CORS_ORIGINS)" = '["https://old.example.com","https://admin.new.example.com"]' ] || fail "CORS does not follow: $(env_get MELORIN_CORS_ORIGINS)"
[ "$(env_get MELORIN_ADMIN_DOMAIN)" = admin.new.example.com ] || fail "the admin domain changed although only the store was given"
called "compose up -d --force-recreate" || fail "the services were not recreated: $(cat "$LOG")"
echo "ok 57 domain set --store: domain, store URLs and CORS written, services recreated"; reset

# 58 a domain that does not point here is refused BEFORE .env is touched; --skip-dns-check waives it
NONINTERACTIVE=1 ds --store old.example.com --yes
[ "$RC" = 1 ] && cmp -s .env "$T/env.orig" && [ ! -s "$LOG" ] && grep -q "Nothing was changed" "$T/err.log" || fail "a domain that does not point here was not refused cleanly (rc=$RC)"
NONINTERACTIVE=1 ds --store old.example.com --skip-dns-check --yes
[ "$RC" = 0 ] && [ "$(env_get MELORIN_DOMAIN)" = old.example.com ] || fail "--skip-dns-check did not allow it (rc=$RC)"
echo "ok 58 DNS first: a refusal changes nothing; --skip-dns-check allows it"; reset

# 59 bad input and no-ops change nothing
ds --store 'not a domain' --yes
[ "$RC" = 2 ] && cmp -s .env "$T/env.orig" && grep -q "Not a valid domain" "$T/err.log" || fail "an invalid domain was not refused (rc=$RC)"
ds --yes
[ "$RC" = 2 ] && grep -q "Give --store" "$T/err.log" || fail "no domain given: not refused (rc=$RC)"
ds --store new.example.com --admin admin.new.example.com --yes
[ "$RC" = 0 ] && [ ! -s "$LOG" ] && grep -q "Nothing to change" "$T/info.log" && cmp -s .env "$T/env.orig" || fail "the domains it already has must be a no-op (rc=$RC)"
ds --store new.example.com --bogus
[ "$RC" = 2 ] || fail "an unknown option was not refused (rc=$RC)"
run do_domain bogus
[ "$RC" = 2 ] || fail "an unknown subcommand was not refused (rc=$RC)"
run do_domain show
grep -q "store: new.example.com" "$T/out.log" && grep -q "admin: admin.new.example.com" "$T/out.log" || fail "domain show: $(cat "$T/out.log")"
echo "ok 59 invalid input, nothing given, nothing to change, unknown options: nothing is written"; reset

# 60 --no-apply, and no terminal without --yes: written, not applied, and it says how
DNS_OLD=203.0.113.5 ds --store old.example.com --no-apply
[ "$RC" = 0 ] && [ "$(env_get MELORIN_DOMAIN)" = old.example.com ] && ! called "compose up" && grep -q "melorin restart" "$T/warn.log" || fail "--no-apply must write and not recreate (rc=$RC)"
reset
DNS_OLD=203.0.113.5 NONINTERACTIVE=1 ds --store old.example.com
[ "$RC" = 0 ] && [ "$(env_get MELORIN_DOMAIN)" = old.example.com ] && ! called "compose up" && grep -q -- "--yes" "$T/warn.log" || fail "without a terminal and without --yes nothing may be recreated (rc=$RC)"
echo "ok 60 --no-apply / no terminal: written, not applied, the way to apply is named"; reset

# 61 only the admin domain: only it and CORS change
DNS_OLD=203.0.113.5 ds --admin admin.old.example.com --yes
[ "$RC" = 0 ] && [ "$(env_get MELORIN_ADMIN_DOMAIN)" = admin.old.example.com ] && [ "$(env_get MELORIN_DOMAIN)" = new.example.com ] && [ "$(env_get MELORIN_STORE_WEB_URL)" = https://new.example.com ] || fail "only the admin domain should change (rc=$RC)"
[ "$(env_get MELORIN_CORS_ORIGINS)" = '["https://new.example.com","https://admin.old.example.com"]' ] || fail "CORS does not follow the admin domain"
echo "ok 61 --admin changes the admin domain and CORS only"; reset

# 62 on a paused system the recreate does not start the bots or jobs
: > var/paused
DNS_OLD=203.0.113.5 ds --store old.example.com --yes
[ "$RC" = 0 ] && called "compose up -d --force-recreate postgres redis api caddy" && ! called "$JOBS_UP" || fail "a domain change on a paused system started a job: $(cat "$LOG")"
echo "ok 62 a domain change keeps a paused system paused"; reset

# 63 on a terminal without --yes it asks before recreating (the menu's apply_env)
DNS_OLD=203.0.113.5 run do_domain set --store old.example.com <<<"y"
[ "$RC" = 0 ] && called "compose up -d --force-recreate" || fail "answering yes did not apply (rc=$RC)"
reset
DNS_OLD=203.0.113.5 run do_domain set --store old.example.com <<<"n"
[ "$RC" = 0 ] && [ "$(env_get MELORIN_DOMAIN)" = old.example.com ] && ! called "compose up" || fail "answering no must keep the services as they are (rc=$RC)"
echo "ok 63 on a terminal it asks before recreating"; reset
# 64 resume right after a restart or a domain change: the api may still be coming up, so the core check is retried, not asked once
: > var/paused; PHASE=swapped
BK_READY_TIMEOUT=10 READY_AFTER=2 run do_resume --yes
[ "$RC" = 0 ] && called "up -d --remove-orphans worker" && [ ! -f var/paused ] || fail "resume gave up on an api that was still coming up (rc=$RC): $(cat "$T/err.log")"
echo "ok 64 resume waits for the core instead of asking once"; reset
# ---- melorin move (lib/backup_move.sh): the guided path on the new server, and the "what now" box
printf 'AGE-SECRET-KEY-1TEST\n' > secrets/backup/age-identity.txt
BK_MOVE_DIR="$T/move"; mkdir -p "$BK_MOVE_DIR"
do_status() { echo "do_status" >> "$LOG"; }
boxes() { grep -c "WHAT TO DO NOW" "$T/out.log" || true; }

# 65 without a terminal it asks nothing and touches nothing
run do_move
[ "$RC" = 2 ] && [ ! -s "$LOG" ] && grep -q "needs a terminal" "$T/err.log" || fail "move without a terminal (rc=$RC)"
bk_is_tty() { true; }
echo "ok 65 the guide needs a terminal"; reset

# 66 stop at step 1, or with end of input: nothing happens here
run do_move <<<$'\nq'
[ "$RC" = 0 ] && [ ! -s "$LOG" ] || fail "q at step 1 must change nothing (rc=$RC): $(cat "$LOG")"
grep -q "docker compose stop telegram_main telegram_reseller worker backup api" "$T/out.log" && grep -q "bot token" "$T/out.log" || fail "step 1 lacks the old-server command or the .env warning"
run do_move </dev/null
[ "$RC" = 0 ] && [ ! -s "$LOG" ] || fail "end of input must change nothing (rc=$RC)"
echo "ok 66 stopping early changes nothing; the old-server commands and the .env warning are shown"; reset

# 67 the whole path: commands filled in with the old address, the newest file and the old key by default, a PAUSED restore, health, box
printf 'old' > "$BK_MOVE_DIR/melorin-20261201T020000Z.mbk.age"
printf 'new' > "$BK_MOVE_DIR/melorin-20261205T020000Z.mbk.age"
touch "$BK_MOVE_DIR/melorin-20261201T020000Z.mbk.age"   # newest by mtime, not by name
printf 'AGE-SECRET-KEY-1OLD\n' > "$BK_MOVE_DIR/age-identity.txt"
run do_move <<<$'198.51.100.20\nn\n\n\n\n\nRESTORE'
[ "$RC" = 0 ] || fail "guided move returned $RC: $(cat "$T/err.log" "$T/out.log")"
grep -q "scp 'root@198.51.100.20:$BK_MOVE_DIR/melorin-\*.mbk.age' $BK_MOVE_DIR/" "$T/out.log" || fail "the copy command was not filled in"
[ "$(cat "$T/incoming")" = new ] && cmp -s "$BK_MOVE_DIR/age-identity.txt" "$T/identity.received" || fail "wrong file or key was restored"
[ -f var/paused ] && ! called "up -d --remove-orphans worker" || fail "the guided restore must stay paused: $(cat "$LOG")"
[ "$(boxes)" = 1 ] && called "do_status" || fail "health check or box missing / shown twice ($(boxes))"
grep -q "melorin resume" "$T/out.log" && grep -q "rm $BK_MOVE_DIR/age-identity.txt" "$T/out.log" && grep -q "rotate-encryption-key" "$T/out.log" \
  && grep -q "new.example.com and admin.new.example.com -> 203.0.113.5" "$T/out.log" || fail "the box lacks a step: $(sed -n '/WHAT TO DO/,$p' "$T/out.log")"
echo "ok 67 guided move: paused restore of the newest file with the old key, then health and the next steps"; reset

# 68 the operator does not type RESTORE: nothing is stopped, no box
run do_move <<<$'\n\n\n\n\nno'
[ "$RC" = 1 ] && ! called "compose stop" && [ "$(boxes)" = 0 ] && [ ! -f var/paused ] || fail "a cancelled guided restore (rc=$RC, boxes=$(boxes))"
echo "ok 68 cancelling at the confirmation changes nothing"; reset

# 69 an address that is not a host name never reaches the printed commands
run do_move <<<$'x; rm -rf /\n\nq'   # past step 1, so the copy commands are printed
grep -q "root@OLD-SERVER" "$T/out.log" && ! grep -q "rm -rf" "$T/out.log" || fail "a bad address was put into a command: $(cat "$T/out.log")"
echo "ok 69 a bad address is not pasted into commands"; reset

# 70 the box only after a restore that came from elsewhere
PLAN_OVERRIDE="${PLAN/add_previous/none}" APPLY_ENV="" run do_restore latest --yes
[ "$RC" = 0 ] && [ "$(boxes)" = 0 ] || fail "a restore of this server's own backup must not show the move box (rc=$RC)"
reset
PLAN_OVERRIDE="${PLAN/add_previous/none}" APPLY_ENV="" run do_restore latest --yes --identity "$BK_MOVE_DIR/age-identity.txt"
[ "$RC" = 0 ] && [ "$(boxes)" = 1 ] && ! grep -q "rotate-encryption-key" "$T/out.log" && ! grep -q "melorin resume" "$T/out.log" || fail "box for another server's key, not paused (rc=$RC)"
echo "ok 70 the next steps appear only when they apply"; reset

# 71 the box speaks about the old address only when the system did not end up on it
PLAN_OVERRIDE="" run do_restore latest --yes --identity "$BK_MOVE_DIR/age-identity.txt"
grep -q "live events" "$T/out.log" && grep -q "Reseller stores" "$T/out.log" && grep -q "OLD server's accounts" "$T/out.log" \
  || fail "the box lacks the address / reseller / sign-in lines: $(sed -n '/WHAT TO DO/,$p' "$T/out.log")"
reset
PLAN_OVERRIDE="${PLAN/\"add_previous\"/\"add_previous\",
  \"domain_action\": \"same\"}" run do_restore latest --yes --identity "$BK_MOVE_DIR/age-identity.txt"
[ "$RC" = 0 ] && [ "$(boxes)" = 1 ] && ! grep -q "live events" "$T/out.log" || fail "same domains must not ask to reconnect anything (rc=$RC)"
echo "ok 71 reconnect advice only when the address changed"; reset

# 72 a changed store address says what still points at the old one; an admin-only change does not
NONINTERACTIVE=1 ds --store moved.example.com --skip-dns-check --no-apply
[ "$RC" = 0 ] && grep -q "live events" "$T/info.log" || fail "a new store address did not mention the panels (rc=$RC)"
reset
NONINTERACTIVE=1 ds --admin moved-admin.example.com --skip-dns-check --no-apply
[ "$RC" = 0 ] && ! grep -q "live events" "$T/info.log" || fail "an admin-only change mentioned the panels (rc=$RC)"
echo "ok 72 a changed store address names what has to follow"; reset

# 73 melorin install on a paused system would start the bots: refused before anything is asked or run
eval "$(sed -n '/^do_install() {/,/^}/p' "$SRC/melorin.sh")"
: > var/paused
EXTERNAL_PROXY=false OPT_EXT="" ASSUME_YES=1 run do_install
[ "$RC" = 1 ] && [ ! -s "$LOG" ] && grep -q "PAUSED" "$T/err.log" || fail "install on a paused system (rc=$RC): $(cat "$T/err.log" "$LOG")"
grep -q '\[ ! -f var/paused \] || fail' "$SRC/scripts/install_server.sh" || fail "install_server.sh lost its pause guard"
echo "ok 73 no install on a paused system"; reset

# ---- fetching over SSH: stand-ins for ssh and scp (the other server is whatever they answer)
ssh() { # logs the call; keeps the script it was sent; answers like the old server
  echo "ssh $*" >> "$LOG"
  case "$*" in *"bash -s"*) cat > "$T/remote.sh"; [ "${SSH_RC:-0}" = 0 ] || return "$SSH_RC"
    printf 'noise\n%s\n' "${SSH_REPLY-MELORIN-FETCH melorin-20261210T020000Z.mbk.age /root/melorin-export.Ab12Cd /opt/melorin}" ;;
  esac
}
scp() { echo "scp $*" >> "$LOG"; local dest="${!#}"; case "$dest" in */age-identity.txt) printf 'AGE-SECRET-KEY-1OLD\n' > "$dest" ;; *) printf 'fetched' > "$dest" ;; esac; }
rm -rf "$BK_MOVE_DIR"

# 74 rehearsal: one question each, the old server is left running, the fetched pair is restored paused
run do_move <<<$'198.51.100.20\n\n\nRESTORE'
[ "$RC" = 0 ] || fail "fetching move returned $RC: $(cat "$T/err.log" "$T/out.log")"
called "root@198.51.100.20 bash -s -- 0" || fail "a rehearsal must not stop the old server: $(grep '^ssh' "$LOG")"
[ "$(cat "$T/incoming")" = fetched ] && grep -q "1OLD" "$T/identity.received" || fail "the fetched file and key were not restored"
[ -f var/paused ] && ! called "up -d --remove-orphans worker" || fail "the fetched restore must stay paused"
[ "$(stat -c %a "$BK_MOVE_DIR/age-identity.txt")" = 600 ] && [ "$(stat -c %a "$BK_MOVE_DIR")" = 700 ] || fail "the key or its folder is readable by others"
called "rm -rf -- '/root/melorin-export.Ab12Cd'" && called "-O exit" || fail "the temporary copy or the shared connection stayed"
! grep -q "scp 'root@" "$T/out.log" && ! grep -q "start api worker backup" "$T/out.log" "$T/warn.log" || fail "a rehearsal showed manual commands: $(cat "$T/out.log")"
bash -n "$T/remote.sh" && grep -q 'docker compose stop telegram_main' "$T/remote.sh" && grep -q 'main "$@" </dev/null' "$T/remote.sh" || fail "the script sent to the old server is broken"
echo "ok 74 the guide fetches a fresh backup and key over SSH and restores it paused"; reset; rm -rf "$BK_MOVE_DIR"

# 75 the real move: only an explicit y stops the old server
run do_move <<<$'198.51.100.20\n\ny\nRESTORE'
[ "$RC" = 0 ] && called "root@198.51.100.20 bash -s -- 1" || fail "the real move did not ask the old server to stop (rc=$RC)"
echo "ok 75 the old server is stopped only on request"; reset; rm -rf "$BK_MOVE_DIR"

# 76 SSH fails: the manual steps follow, and nothing changes here
SSH_RC=255 run do_move <<<$'198.51.100.20\n\ny\nq'
[ "$RC" = 0 ] && ! called "compose " && ! called "^scp " && grep -q "Step 1 of 5" "$T/out.log" || fail "no fallback after a failed connection (rc=$RC): $(cat "$LOG")"
grep -q "did not work" "$T/warn.log" && grep -q "start api worker backup" "$T/warn.log" || fail "the failure did not say how to restart the old server"
unset SSH_RC
echo "ok 76 a failed connection falls back to the manual steps"; reset; rm -rf "$BK_MOVE_DIR"

# 77 a hostile or garbled answer from the other machine never reaches a path or a command
for reply in "MELORIN-FETCH ../../etc/passwd /root/melorin-export.a /opt/melorin" "MELORIN-FETCH melorin-20261210T020000Z.mbk.age /root/melorin-export.a';reboot;' /opt/melorin" "nothing"; do
  SSH_REPLY="$reply" run do_move <<<$'198.51.100.20\n\n\nq'
  [ "$RC" = 0 ] && ! called "^scp " && ! called "reboot" && ! called "rm -rf" || fail "a bad reply was used: $reply / $(cat "$LOG")"
done
echo "ok 77 only the expected shapes are accepted from the old server"; reset; rm -rf "$BK_MOVE_DIR"
unset -f ssh scp

# 78 a bundle named on the command line that lies in the move folder is imported, with the key beside it
mkdir -p "$BK_MOVE_DIR"; printf 'brought' > "$BK_MOVE_DIR/melorin-20261211T020000Z.mbk.age"; printf 'AGE-SECRET-KEY-1OLD\n' > "$BK_MOVE_DIR/age-identity.txt"
run do_restore melorin-20261211T020000Z.mbk.age --yes
[ "$RC" = 0 ] && [ "$(cat "$T/incoming")" = brought ] && grep -q "1OLD" "$T/identity.received" || fail "the file at hand was not used (rc=$RC): $(cat "$T/err.log")"
echo "ok 78 restore NAME picks up the file that was brought over"; reset; rm -rf "$BK_MOVE_DIR"

# 79 a name that is nowhere: the answer says how to bring it here
PLAN_RC=1 PLAN_ERR="error [backup_not_found]: backup 'melorin-20261211T020000Z.mbk.age' not found in var/backups" run do_restore melorin-20261211T020000Z.mbk.age --yes
[ "$RC" = 1 ] && grep -q "not on THIS server" "$T/err.log" && grep -q "melorin move" "$T/out.log" || fail "no way forward for a missing backup (rc=$RC): $(cat "$T/err.log" "$T/out.log")"
echo "ok 79 a missing backup says how to bring it over"; reset

rm -f var/backup-key-saved; printf 'AGE-SECRET-KEY-1TEST\n' > secrets/backup/age-identity.txt
echo "backup CLI tests passed"
