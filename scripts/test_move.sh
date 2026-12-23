#!/usr/bin/env bash
# Offline test of `melorin export` / `melorin move` (lib/move_kit.sh, lib/backup_move.sh) and of finding the key for a backup file
# (lib/backup_cli.sh). Docker, the Python engine, ssh and scp are stand-ins; openssl, tar and the sealing are real.
# shellcheck disable=SC2034  # variables are read by the sourced libraries
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $*"; exit 1; }

APP_DIR="$T/app"; OLD="$T/old"; HOME_DIR="$T/root"
mkdir -p "$APP_DIR/secrets/backup" "$APP_DIR/var" "$OLD" "$HOME_DIR"; cd "$APP_DIR"
ORIG_PWD="$HOME_DIR"
BK_KEY_DIRS=("$HOME_DIR"); BK_MOVE_DIR="$HOME_DIR/melorin-move"; BK_EXPORT_DIR="$HOME_DIR"; export CRED_FILE="$HOME_DIR/melorin-credentials.txt"
LOG="$T/calls.log"
# shellcheck source=lib/common.sh
. "$SRC/scripts/lib/common.sh"
info() { echo "$*" >>"$T/out.info"; }; ok() { echo "$*"; }; warn() { echo "$*" >&2; }; err() { echo "ERR: $*" >&2; }; pause() { :; }
installed() { [ "${INSTALLED:-1}" = 1 ]; }
env_get() { sed -n "s/^$1=//p" "$APP_DIR/.env" | tail -n1; }
env_set() { grep -v "^$1=" "$APP_DIR/.env" >"$APP_DIR/.env.new" || true; printf '%s=%s\n' "$1" "$2" >>"$APP_DIR/.env.new"; mv "$APP_DIR/.env.new" "$APP_DIR/.env"; }
set_cors() { :; }; server_ip() { echo 203.0.113.5; }; domain_ip() { echo 203.0.113.5; }
ver_current() { echo v9.9.9; }
export BK_POLL=0 BK_READY_TIMEOUT=1 BK_JOBS_TIMEOUT=1
for lib in backup_cli backup_domains backup_pause move_kit backup_move; do
  # shellcheck source=/dev/null
  . "$SRC/scripts/lib/$lib.sh"
done
confirm() { local a; read -r a || a=""; a="${a:-${2:-n}}"; [[ "$a" =~ ^[Yy] ]]; }
bk_is_tty() { true; }
do_status() { echo "do_status" >>"$LOG"; }

NAME=melorin-20261222T223712Z.mbk.age
PLAN='{
  "backup": "'"$NAME"'",
  "created_at": "2026-12-22T22:37:12+00:00",
  "rows_total": 87,
  "storage_files": 7,
  "alembic_revision": "0005_upstream_bot_ops",
  "revision_state": "current",
  "key_action": "add_previous",
  "live_rows_total": 9,
  "age_hours": 1.0
}'
compose() { # fake: the engine "opens" a bundle only with the identity whose secret is in $T/right-key
  echo "compose $*" >>"$LOG"
  local got=""
  case "$*" in *"--identity -"*) got="$(cat)" ;; esac
  case "$*" in
    *"--no-deps api python -c"*) echo "${BUILT_VERSION:-}" ;;   # before the engine calls: its python source says 'import'
    *"cat > "*) cat >"$T/incoming" ;;
    *"import "*) if grep -qF "$(cat "$T/right-key")" <<<"$got"; then printf '%s\n' "$got" >"$T/identity.used"; echo "$NAME"
                 else echo "error [identity_mismatch]: wrong key" >&2; return 1; fi ;;
    *"restore status"*) printf '{\n  "phase": "%s"\n}\n' "$([ -f "$T/swapped" ] && echo swapped || echo none)" ;;
    *"restore plan"*) printf '%s\n' "$PLAN" ;;
    *"restore apply"*) : >"$T/swapped"; echo 'RESULT {"status": "swapped"}' ;;
    *"restore commit"*) rm -f "$T/swapped" ;;
    *"config --services"*) printf 'postgres\nredis\napi\nworker\ntelegram_main\ntelegram_reseller\nbackup\ncaddy\n' ;;
    *"melorin.worker.backup_run"*) echo "backup succeeded: $NAME (1.0 MB)" ;;
    *"backup cat /app/var/backups/"*) local f="$*"; f="${f##*/}"; [ "$f" = "$NAME" ] && printf 'the-bundle' || return 1 ;;
    *"exec -T api python"*) cat >/dev/null ;;
  esac
  return 0
}
reset_state() {
  rm -rf "$HOME_DIR" "$T/swapped" "$T/incoming" "$T/identity.used" var/paused var/env.before-restore; mkdir -p "$HOME_DIR"; : >"$LOG"; : >"$T/out.info"
  printf 'MELORIN_ENCRYPTION_KEY=new\nMELORIN_DOMAIN=new.example.com\nMELORIN_ADMIN_DOMAIN=admin.new.example.com\nPOSTGRES_PASSWORD=new-db-pass\n' >"$APP_DIR/.env"
  printf 'AGE-SECRET-KEY-1NEW\n' >"$APP_DIR/secrets/backup/age-identity.txt"
  printf 'AGE-SECRET-KEY-1OLD\n' >"$T/right-key"
}
run() { set +e; "$@" >"$T/out.log" 2>&1; RC=$?; set -e; }
out() { cat "$T/out.log" "$T/out.info"; }
has() { grep -q -- "$1" < <(out); }   # not a pipe: grep -q under pipefail can report a false failure
called() { grep -q -- "$1" "$LOG"; }

# 1 the reported case: a backup and the old key (any file name) lie in /root; the key is found without asking about it
reset_state
printf 'bundle' >"$HOME_DIR/$NAME"; printf '# created\nAGE-SECRET-KEY-1OLD\n' >"$HOME_DIR/age-identity-old.txt"; printf 'not a key\n' >"$HOME_DIR/notes.txt"
ASSUME_YES=1 run do_restore --from "$HOME_DIR/$NAME"
[ "$RC" = 0 ] && grep -q 1OLD "$T/identity.used" && has "age-identity-old.txt" || fail "the old key next to the backup was not used (rc=$RC): $(out)"
echo "ok 1 the key next to the backup is found by itself"

# 2 no fitting key anywhere, unattended: clear reason, nothing stopped
reset_state
printf 'bundle' >"$HOME_DIR/$NAME"
ASSUME_YES=1 run do_restore --from "$HOME_DIR/$NAME"
[ "$RC" = 1 ] && ! called "compose stop" && has "ANOTHER server" || fail "no explanation when no key fits (rc=$RC): $(out)"
echo "ok 2 without a fitting key nothing changes and the reason is given"

# 3 ... on a terminal it asks for the path and goes on with it
reset_state
printf 'bundle' >"$HOME_DIR/$NAME"; mkdir -p "$T/elsewhere"; printf 'AGE-SECRET-KEY-1OLD\n' >"$T/elsewhere/k.txt"
run do_restore --from "$HOME_DIR/$NAME" < <(printf '%s\nRESTORE\n' "$T/elsewhere/k.txt")
[ "$RC" = 0 ] && grep -q 1OLD "$T/identity.used" || fail "the typed key path was not used (rc=$RC): $(out)"
echo "ok 3 asked for the key only when none was found"

# 4 a named key is the only one tried
reset_state
printf 'bundle' >"$HOME_DIR/$NAME"; printf 'AGE-SECRET-KEY-1OLD\n' >"$HOME_DIR/good.txt"; printf 'AGE-SECRET-KEY-1BAD\n' >"$HOME_DIR/bad.txt"
ASSUME_YES=1 run do_restore --from "$HOME_DIR/$NAME" --identity "$HOME_DIR/bad.txt"
[ "$RC" = 1 ] && [ ! -f "$T/identity.used" ] || fail "--identity must not be replaced by a guess (rc=$RC)"
echo "ok 4 --identity is respected"

# 5 export: one sealed file; the code opens it; only the operator's settings travel
reset_state
printf 'MELORIN_TELEGRAM_TOKEN=123:abc\nALERT_TELEGRAM_CHAT_ID=42\nMELORIN_JWT_SECRET=server-secret\nMELORIN_BOOTSTRAP_ADMIN_EMAIL=me@example.com\n' >>"$APP_DIR/.env"
MELORIN_KIT_CODE="abcd-efgh-jkmn-pqrs-tuvw" run do_export --keep-running --out "$HOME_DIR/melorin-transfer-20261223T000000Z.kit"
KIT="$HOME_DIR/melorin-transfer-20261223T000000Z.kit"
[ "$RC" = 0 ] && [ -f "$KIT" ] && [ "$(stat -c %a "$KIT")" = 600 ] || fail "export failed (rc=$RC): $(out)"
grep -aq "AGE-SECRET\|123:abc\|the-bundle" "$KIT" && fail "the kit is not sealed"
! called "compose stop" || fail "--keep-running stopped the server"
has "abcd-efgh-jkmn-pqrs-tuvw" || fail "the code was not shown"
mkdir -p "$T/x"; run bk_kit_open "$KIT" "$T/x" "ABCD EFGH JKMN PQRS TUVW"
[ "$RC" = 0 ] && [ "$(cat "$T/x/$NAME")" = the-bundle ] && grep -q 1NEW "$T/x/age-identity.txt" || fail "the code did not open the kit (rc=$RC): $(out)"
grep -q "MELORIN_TELEGRAM_TOKEN=123:abc" "$T/x/settings.env" && grep -q "ALERT_TELEGRAM_CHAT_ID=42" "$T/x/settings.env" || fail "settings missing"
grep -q "JWT\|POSTGRES" "$T/x/settings.env" && fail "a server secret travelled"
grep -q "^domain=new.example.com" "$T/x/kit.info" || fail "kit.info lacks the domain"
rm -rf "$T/x"; mkdir -p "$T/x"
run bk_kit_open "$KIT" "$T/x" "zzzz-zzzz-zzzz-zzzz-zzzz"; [ "$RC" = 2 ] && [ -z "$(ls -A "$T/x")" ] || fail "a wrong code (rc=$RC)"
cp "$KIT" "$T/bad.kit"; printf 'x' >>"$T/bad.kit"
run bk_kit_open "$T/bad.kit" "$T/x" "abcd-efgh-jkmn-pqrs-tuvw"; [ "$RC" = 2 ] && [ -z "$(ls -A "$T/x")" ] || fail "a damaged kit (rc=$RC)"
run do_export --stop --out "$HOME_DIR/two.kit"
[ "$RC" = 0 ] && called "compose stop telegram_main telegram_reseller worker backup api" || fail "--stop must stop before the backup (rc=$RC)"
[[ "$(bk_kit_code)" =~ ^([a-hj-km-np-z2-9]{4}-){4}[a-hj-km-np-z2-9]{4}$ ]] || fail "code format: $(bk_kit_code)"
cp "$KIT" "$T/the.kit"
echo "ok 5 export: sealed, opened only by its code, server secrets stay behind"

# 6 a kit that holds something else is not unpacked
mkdir -p "$T/evil/sub"; echo x >"$T/evil/sub/passwd"
bk_kit_seal "$T/evil" "$T/evil.kit" code1234
rm -rf "$T/x"; mkdir -p "$T/x"; run bk_kit_open "$T/evil.kit" "$T/x" code1234
[ "$RC" = 1 ] && [ ! -e "$T/x/sub" ] || fail "unexpected content was unpacked (rc=$RC)"
rm -rf "$T/evil"; mkdir -p "$T/evil"; ln -s /etc/passwd "$T/evil/age-identity.txt"
bk_kit_seal "$T/evil" "$T/evil.kit" code1234
run bk_kit_open "$T/evil.kit" "$T/x" code1234
[ "$RC" = 1 ] && [ ! -e "$T/x/age-identity.txt" ] || fail "a link was unpacked (rc=$RC)"
echo "ok 6 only the four expected plain files are unpacked"

# 7 move from a kit on an installed server: restore paused, settings copied, bots only on a yes
reset_state; cp "$T/the.kit" "$HOME_DIR/melorin-transfer-20261223T000000Z.kit"; printf 'AGE-SECRET-KEY-1NEW\n' >"$T/right-key"
# the old server of this test is "NEW" above (it made the kit); the receiving one gets another key
printf 'AGE-SECRET-KEY-1RECEIVER\n' >"$APP_DIR/secrets/backup/age-identity.txt"
run do_move < <(printf '\nabcd-efgh-jkmn-pqrs-tuvw\nRESTORE\nn\n')
[ "$RC" = 0 ] || fail "move from a kit (rc=$RC): $(out)"
[ "$(cat "$T/incoming")" = the-bundle ] && [ -f var/paused ] && ! called "up -d --remove-orphans worker" || fail "not restored paused: $(cat "$LOG")"
[ "$(env_get MELORIN_TELEGRAM_TOKEN)" = 123:abc ] && [ "$(env_get POSTGRES_PASSWORD)" = new-db-pass ] && [ "$(env_get MELORIN_DOMAIN)" = new.example.com ] || fail "settings: $(cat .env)"
called "force-recreate" && has "melorin resume" && [ -f "$BK_MOVE_DIR/old-server-key.txt" ] && [ "$(stat -c %a "$BK_MOVE_DIR/old-server-key.txt")" = 600 ] || fail "after the restore: $(out)"
ls /tmp/tmp.*/settings.env >/dev/null 2>&1 && grep -l "123:abc" /tmp/tmp.*/settings.env 2>/dev/null | grep -v "^$T" && fail "settings stayed in a temporary folder"
echo "ok 7 move from a transfer file: paused restore, settings copied, way forward shown"

# 8 ... and yes starts the bots
reset_state; cp "$T/the.kit" "$HOME_DIR/m.kit"; printf 'AGE-SECRET-KEY-1NEW\n' >"$T/right-key"; printf 'AGE-SECRET-KEY-1RECEIVER\n' >"$APP_DIR/secrets/backup/age-identity.txt"
bk_locked() { "$@"; }
run do_move "$HOME_DIR/m.kit" < <(printf 'abcd-efgh-jkmn-pqrs-tuvw\nRESTORE\ny\n')
[ "$RC" = 0 ] && called "up -d --remove-orphans worker" && [ ! -f var/paused ] || fail "yes did not start the bots (rc=$RC): $(out)"
echo "ok 8 the bots start only when asked"

# 9 an empty server: installed first with the old domains and WITHOUT the bot token, then restored without typing RESTORE
reset_state; cp "$T/the.kit" "$HOME_DIR/m.kit"; printf 'AGE-SECRET-KEY-1NEW\n' >"$T/right-key"; printf 'AGE-SECRET-KEY-1RECEIVER\n' >"$APP_DIR/secrets/backup/age-identity.txt"
do_install() { echo "do_install domain=$OPT_DOMAIN admin=$OPT_ADMIN_DOMAIN email=$OPT_EMAIL token=${MAIN_BOT_TOKEN:-none} dns_skip=$OPT_SKIP_DNS noninteractive=$NONINTERACTIVE" >>"$LOG"; : >"$T/installed"; }
installed() { [ -f "$T/installed" ]; }
rm -f "$T/installed"; printf 'password=fresh-one\n' >"$CRED_FILE"
MAIN_BOT_TOKEN=999:zzz run do_move "$HOME_DIR/m.kit" < <(printf 'abcd-efgh-jkmn-pqrs-tuvw\n\nn\n')
[ "$RC" = 0 ] || fail "move onto an empty server (rc=$RC): $(out)"
called "do_install domain=new.example.com admin=admin.new.example.com email=me@example.com token=none dns_skip=1 noninteractive=1" || fail "install arguments: $(grep do_install "$LOG")"
called "restore apply" || fail "nothing was restored on the fresh server"
read -r cred_first <"$CRED_FILE"; [[ "$cred_first" == *"NOT VALID"* ]] && grep -q "^password=fresh-one" "$CRED_FILE" && [ "$(stat -c %a "$CRED_FILE")" = 600 ] || fail "the first-login file of the fresh install was not marked as replaced"
echo "ok 9 an empty server is installed first and then restored"

# 9b an installed server whose images are older than the files is updated before the restore; matching versions are left alone
mkdir -p "$APP_DIR/apps/api"; printf '[project]\nname = "melorin-api"\nversion = "0.3.0"\n[tool.x]\n' >"$APP_DIR/apps/api/pyproject.toml"
installed() { [ "${INSTALLED:-1}" = 1 ]; }
do_update() { echo "do_update" >>"$LOG"; return "${UPDATE_RC:-0}"; }
move_built() { # move_built BUILT_VERSION
  reset_state; cp "$T/the.kit" "$HOME_DIR/m.kit"; printf 'AGE-SECRET-KEY-1NEW\n' >"$T/right-key"; printf 'AGE-SECRET-KEY-1RECEIVER\n' >"$APP_DIR/secrets/backup/age-identity.txt"
  BUILT_VERSION="$1" run do_move "$HOME_DIR/m.kit" < <(printf 'abcd-efgh-jkmn-pqrs-tuvw\nRESTORE\nn\n')
}
move_built 0.1.0; [ "$RC" = 0 ] && called "do_update" && called "restore apply" || fail "older images were not updated first (rc=$RC): $(out)"
move_built 0.3.0; [ "$RC" = 0 ] && ! called "do_update" || fail "a current server was updated (rc=$RC)"
# the first-login file of an earlier install here is replaced too, and it is marked only once
move_old_login() { reset_state; printf 'password=old-install\n' >"$CRED_FILE"; cp "$T/the.kit" "$HOME_DIR/m.kit"; printf 'AGE-SECRET-KEY-1NEW\n' >"$T/right-key"
  printf 'AGE-SECRET-KEY-1RECEIVER\n' >"$APP_DIR/secrets/backup/age-identity.txt"; BUILT_VERSION=0.3.0 run do_move "$HOME_DIR/m.kit" < <(printf 'abcd-efgh-jkmn-pqrs-tuvw\nRESTORE\nn\n'); }
move_old_login; [ "$RC" = 0 ] || fail "move failed (rc=$RC): $(out)"
read -r cred_first <"$CRED_FILE"; [[ "$cred_first" == *"NOT VALID"* ]] || fail "the login file of an earlier install was left looking valid"
bk_move_mark_credentials "$CRED_FILE"; [ "$(grep -c "NOT VALID" "$CRED_FILE")" = 1 ] || fail "the login file was marked twice"
UPDATE_RC=1 move_built 0.1.0; [ "$RC" = 1 ] && ! called "restore apply" || fail "a failed update must stop the move (rc=$RC)"
echo "ok 9b a server with older images is updated before the restore"

# 10 over SSH: same path, the old server's settings travel too
reset_state; : >"$T/installed"
ssh() { echo "ssh $*" >>"$LOG"; case "$*" in *"bash -s"*) cat >"$T/remote.sh"; [ "${SSH_RC:-0}" = 0 ] || return "$SSH_RC"
  printf 'noise\n%s\n' "${SSH_REPLY-MELORIN-FETCH $NAME /root/melorin-export.Ab12Cd /opt/melorin}" ;; esac; }
scp() { echo "scp $*" >>"$LOG"; local d="${!#}"; case "$d" in */age-identity.txt) echo AGE-SECRET-KEY-1OLD >"$d" ;; */settings.env) echo MELORIN_TELEGRAM_TOKEN=555:ssh >"$d" ;; */kit.info) echo format=1 >"$d" ;; *) printf fetched >"$d" ;; esac; }
run do_move root@198.51.100.20 < <(printf '\nRESTORE\nn\n')
[ "$RC" = 0 ] && called "bash -s -- 0 MELORIN_TELEGRAM_TOKEN" && [ "$(cat "$T/incoming")" = fetched ] && [ "$(env_get MELORIN_TELEGRAM_TOKEN)" = 555:ssh ] \
  && called "rm -rf -- '/root/melorin-export.Ab12Cd'" || fail "move over SSH (rc=$RC): $(out)"
bash -n "$T/remote.sh" && grep -q 'docker compose stop telegram_main' "$T/remote.sh" || fail "the script sent to the old server is broken"
echo "ok 10 move over SSH"

# 11 a hostile answer from the other machine reaches no path and no command; nothing changes here
for reply in "MELORIN-FETCH ../../etc/passwd /root/melorin-export.a /opt/melorin" "MELORIN-FETCH $NAME /root/melorin-export.a';reboot;' /opt/melorin" "nothing"; do
  reset_state
  SSH_REPLY="$reply" run do_move 198.51.100.20 < <(printf '\n')
  [ "$RC" = 1 ] && ! called "^scp " && ! called reboot && ! called "compose " || fail "a bad reply was used: $reply / $(cat "$LOG")"
done
echo "ok 11 only the expected shapes are accepted from the old server"

# 11b the old server is stopped only on request; a failed connection changes nothing here and says how to start the old one again
reset_state
run do_move 198.51.100.20 < <(printf 'y\nRESTORE\nn\n')
[ "$RC" = 0 ] && called "bash -s -- 1" || fail "the real move did not ask the old server to stop (rc=$RC): $(out)"
reset_state
SSH_RC=255 run do_move 198.51.100.20 < <(printf 'y\n')
[ "$RC" = 1 ] && ! called "compose " && ! called "^scp " && has "did not work" && has "start api worker backup" || fail "no way forward after a failed connection (rc=$RC): $(out)"
unset SSH_RC
echo "ok 11b stopping the old server is opt-in; a failed connection is explained"

# 12 what was typed is classified, never executed
[ "$(bk_move_source root@198.51.100.20)" = "ssh 198.51.100.20" ] && [ "$(bk_move_source old.example.com)" = "ssh old.example.com" ] || fail "address not recognised"
! bk_move_source 'x; rm -rf /' >/dev/null && ! bk_move_source /no/such.kit >/dev/null && ! bk_move_source missing.kit >/dev/null || fail "junk accepted as a source"
echo "ok 12 sources are recognised"

echo "move tests passed"
