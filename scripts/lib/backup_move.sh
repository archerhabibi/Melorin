#!/usr/bin/env bash
# shellcheck shell=bash
# `melorin move`: bring an installation from another server to this one, and the "what now" box after such a restore.
#
# One command, whatever the operator has: the transfer file of `melorin export` (lib/move_kit.sh), the old server's address (fetched over
# SSH, the old password typed once), or a bare backup file (its key is looked for next to it). All three first become the same folder
# (backup, old key, settings); then: install here if needed -> restore PAUSED (bots and jobs stay down) -> copy the settings -> ask
# whether to start the bots.
#
# Sourced by melorin.sh after lib/backup_cli.sh (do_restore, bk_path, bk_is_tty, bk_ssh_addr, bk_key_candidates), lib/backup_domains.sh,
# lib/backup_pause.sh (do_resume) and lib/move_kit.sh. installed, do_install, do_status, confirm, ask_domain, ask_email, env_get,
# server_ip, info, ok, warn, err, do_update and APP_DIR are melorin.sh's.

BK_MOVE_DIR="${BK_MOVE_DIR:-/root/melorin-move}"   # where the old server's key is kept after a move, and a place to drop files

bk_rule() { printf '  %s\n' "--------------------------------------------------------------------------------"; }
bk_move_title() { echo; bk_rule; printf '  %s%s%s\n' "${CB:-}" "$1" "${C0:-}"; bk_rule; }
bk_secrets_sha() { grep '^AGE-SECRET-KEY-' "$1" 2>/dev/null | sha256sum; }   # compares two key files without ever showing a key

# The newest transfer file at hand, by name (the name carries the UTC time; scp resets mtimes).
# shellcheck disable=SC2012  # our own melorin-transfer-<UTC>.kit names: no spaces, no newlines
bk_move_newest_kit() {
  local d
  for d in "${ORIG_PWD:-$PWD}" "${BK_EXPORT_DIR:-/root}" "$BK_MOVE_DIR"; do ls -1 "$d"/melorin-transfer-*.kit 2>/dev/null; done \
    | awk -F/ '{print $NF "\t" $0}' | sort | tail -n1 | cut -f2
}

# Brings the newest state of the OLD server into DIR over SSH: a fresh backup made there, the key that opens it and the portable
# settings. One shared SSH connection, so the password is typed once. Nothing there is stopped unless STOP=1. No secret is printed.
bk_move_fetch() { # bk_move_fetch HOST STOP(0|1) DIR
  local host="$1" stop="$2" into="$3" sock out="" name="" dir="" app="" scp_host rc=0
  local -a opt
  sock="$(mktemp -d)" || return 1
  opt=(-o ControlMaster=auto -o "ControlPath=$sock/s" -o ControlPersist=900 -o ConnectTimeout=20)
  scp_host="$host"; [[ "$host" != *:* ]] || scp_host="[$host]"
  info "Connecting to root@$host (type ITS root password; answer 'yes' if ssh asks about the fingerprint)..."
  out="$(ssh "${opt[@]}" "root@$host" "bash -s -- $stop ${BK_PORTABLE_KEYS[*]}" <<'REMOTE'
main() {
  set -eu
  export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
  stop="$1"; shift
  cli="$(command -v melorin)" || { echo "Melorin is not installed on that server." >&2; exit 3; }
  app="$(dirname "$(readlink -f "$cli")")"
  cd "$app"
  [ -s secrets/backup/age-identity.txt ] || { echo "The backup key is not on that server (it was removed there)." >&2; exit 4; }
  if [ "$stop" = 1 ]; then
    echo ">> Stopping the old server's bots, background jobs and panel..." >&2
    docker compose stop telegram_main telegram_reseller worker backup api >&2
  fi
  echo ">> Making a fresh backup on the old server..." >&2
  log="$(melorin backup now 2>&1)" || { printf '%s\n' "$log" >&2; exit 5; }
  name="$(printf '%s\n' "$log" | sed -n 's/.*backup succeeded: \(melorin-[0-9TZ-]*\.mbk\.age\).*/\1/p' | head -n1)"
  [ -n "$name" ] || { printf '%s\n' "$log" >&2; exit 5; }
  dir="$(mktemp -d /root/melorin-export.XXXXXX)"
  melorin backup download "$name" "$dir" >&2
  umask 077
  for k in "$@"; do v="$(sed -n "s/^$k=//p" .env | tail -n1)"; [ -z "$v" ] || printf '%s=%s\n' "$k" "$v"; done >"$dir/settings.env"
  printf 'format=1\ndomain=%s\nadmin_domain=%s\n' "$(sed -n 's/^MELORIN_DOMAIN=//p' .env | tail -n1)" "$(sed -n 's/^MELORIN_ADMIN_DOMAIN=//p' .env | tail -n1)" >"$dir/kit.info"
  printf 'MELORIN-FETCH %s %s %s\n' "$name" "$dir" "$app"
}
main "$@" </dev/null
REMOTE
)" || rc=$?
  if [ "$rc" = 0 ]; then
    read -r _ name dir app <<<"$(printf '%s\n' "$out" | grep '^MELORIN-FETCH ' | tail -n1)"
    # these three come from the other machine: only the expected shapes may reach a path or a command
    if [[ "$name" =~ ^melorin-[0-9]{8}T[0-9]{6}Z(-[0-9]+)?\.mbk\.age$ && "$dir" =~ ^/root/melorin-export\.[A-Za-z0-9]+$ && "$app" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
      info "Copying the backup, its key and your settings..."
      ( umask 077
        scp "${opt[@]}" "root@$scp_host:$dir/$name" "$into/$name" \
          && scp "${opt[@]}" "root@$scp_host:$dir/settings.env" "$into/settings.env" \
          && scp "${opt[@]}" "root@$scp_host:$dir/kit.info" "$into/kit.info" \
          && scp "${opt[@]}" "root@$scp_host:$app/secrets/backup/age-identity.txt" "$into/age-identity.txt" ) || rc=1
      ssh "${opt[@]}" "root@$host" "rm -rf -- '$dir'" </dev/null || warn "The temporary copy stayed on the old server: $dir"
    else
      err "The old server did not say which backup it made."; rc=1
    fi
  fi
  ssh "${opt[@]}" -O exit "root@$host" </dev/null >/dev/null 2>&1 || true
  rm -rf "$sock"
  return "$rc"
}

# The first-login file of an install on this server names an account that the old server's database has just replaced.
bk_move_mark_credentials() { # bk_move_mark_credentials FILE
  [ -f "$1" ] || return 0
  local first=""; read -r first <"$1" || true
  [[ "$first" != "# NOT VALID"* ]] || return 0
  ( umask 077
    { echo "# NOT VALID after the move: the old server's database replaced this account. Sign in with the OLD server's accounts."
      echo "# (It works again only after 'melorin restore --rollback'.)"
      cat "$1"; } >"$1.tmp" && mv "$1.tmp" "$1" ) || warn "Note: $1 no longer works (the old server's accounts replaced it)."
}

usage_move() {
  cat <<'HELP'
melorin move [FILE.kit | root@OLD-SERVER | BACKUP.mbk.age] [--identity KEY-FILE]
  Brings a Melorin installation from another server to THIS one (and installs Melorin here first when it is not there).
    FILE.kit          the transfer file made on the old server with:  melorin export      (easiest)
    root@OLD-SERVER   fetch everything from the old server over SSH (you type its password)
    BACKUP.mbk.age    a backup file you copied here; its key file is looked for next to it
  The restore starts paused: bots and background jobs stay down until you say so (or: melorin resume).
  Unattended: MELORIN_KIT_CODE=... melorin move FILE.kit --domains keep-old --yes
HELP
}

bk_move_source() { # bk_move_source TEXT -> "kit PATH" | "bundle PATH" | "ssh HOST"; 1 = none of them
  local s="$1" p host
  p="$(bk_path "$s")"
  if [ -f "$p" ]; then
    if bk_is_kit "$p"; then echo "kit $p"; return 0; fi
    [[ "$p" == *.mbk.age ]] && { echo "bundle $p"; return 0; }
    return 1
  fi
  host="${s#root@}"
  [[ "$s" != */* && "$s" != *.kit && "$s" != *.age && "$host" =~ ^[A-Za-z0-9._:-]+$ && "$host" == *[.:]* ]] && { echo "ssh $host"; return 0; }
  return 1
}

# Fills WORK with backup + key + settings. 1 = the operator stopped or the source could not be read.
bk_move_collect() { # bk_move_collect KIND VALUE WORK IDENTITY
  local kind="$1" value="$2" work="$3" idf="$4" code n rc stop=0 key
  case "$kind" in
    kit)
      for n in 1 2 3; do
        code="${MELORIN_KIT_CODE:-}"
        [ -n "$code" ] || { bk_ask "Transfer code (shown by 'melorin export' on the old server): " code || return 1; }
        rc=0; bk_kit_open "$value" "$work" "$code" || rc=$?
        [ "$rc" != 0 ] || return 0
        [ "$rc" = 2 ] || return 1
        err "That code does not open the file (or the file was damaged while copying)."
        [ -z "${MELORIN_KIT_CODE:-}" ] || return 1
      done
      return 1 ;;
    ssh)
      command -v ssh >/dev/null && command -v scp >/dev/null || { err "ssh/scp are not installed here (apt-get install openssh-client)."; return 1; }
      echo "Moving for real? 'y' stops the OLD server's store, panel and bots BEFORE the backup, so nothing is written after it."
      echo "Just Enter is a rehearsal: the old server keeps running."
      ! confirm "Stop the old server first?" n || stop=1
      [ "${UI_CANCELLED:-0}" != 1 ] || return 1
      bk_move_fetch "$value" "$stop" "$work" || {
        warn "Fetching over SSH did not work (the reason is above). Instead, on the old server run 'melorin export' and bring the file here."
        [ "$stop" != 1 ] || warn "If the old server was already stopped, start it there with: cd /opt/melorin && docker compose start api worker backup telegram_main telegram_reseller"
        return 1
      } ;;
    bundle)
      ( umask 077; cp "$value" "$work/$(basename "$value")" ) || return 1
      if [ -z "$idf" ]; then
        # one key file next to it: that is the one; several: the restore tries each
        key="$(bk_key_candidates "$value" | grep -v -x -F "$APP_DIR/secrets/backup/age-identity.txt" | head -n1)"
        while [ -z "$key" ]; do
          warn "The key file of the old server was not found (it is /opt/melorin/secrets/backup/age-identity.txt there)."
          [ "${NONINTERACTIVE:-0}" != 1 ] || return 1
          bk_ask "Path of the old key file (q = stop): " key || return 1
          [[ ! "$key" =~ ^[Qq]$ ]] || { UI_CANCELLED=1; info "Nothing was changed."; return 1; }
          key="$(bk_path "$key")"; [ -f "$key" ] || { err "File not found: $key"; key=""; }
        done
      fi ;;
  esac
}

# Installs Melorin on an empty server with what the old one used, WITHOUT the bot token: two servers must not poll Telegram at once.
bk_move_install() { # bk_move_install WORK DOMAINS(ask|keep-old)
  local work="$1" mode="$2" d a mail
  d="$(bk_settings_get "$work/kit.info" domain)"; a="$(bk_settings_get "$work/kit.info" admin_domain)"
  bk_move_title "Installing Melorin on this server first"
  if ! { valid_domain "$d" && valid_domain "$a"; }; then d=""; a=""; fi
  if [ -n "$d" ] && [ "$mode" != keep-old ]; then
    echo "  The old server used:  store $d   admin $a"
    echo "  Keeping them is normal for a move: afterwards you point their DNS records at this server."
    confirm "Use the same domains here?" y || { d=""; a=""; }
    [ "${UI_CANCELLED:-0}" != 1 ] || return 1
  fi
  if [ -z "$d" ]; then
    [ "${NONINTERACTIVE:-0}" != 1 ] || { err "The domains are not known; install first (melorin install ...), then run melorin move."; return 1; }
    ask_domain "Store domain for this server" || return 1; d="$REPLY_DOMAIN"
    while true; do
      ask_domain "Admin panel domain for this server" || return 1; a="$REPLY_DOMAIN"
      [ "$a" = "$d" ] || break
      warn "The admin domain must be different from the store domain."
    done
  fi
  mail="$(bk_settings_get "$work/settings.env" MELORIN_BOOTSTRAP_ADMIN_EMAIL)"
  if ! valid_email "$mail"; then
    [ "${NONINTERACTIVE:-0}" != 1 ] || { err "No admin e-mail is known; install first, then run melorin move."; return 1; }
    ask_email "Admin e-mail" || return 1; mail="$REPLY_EMAIL"
  fi
  # DNS usually still points at the old server at this moment: that must not stop a move (certificates follow once it points here)
  # shellcheck disable=SC2034  # the OPT_* variables are read by do_install (melorin.sh)
  ( unset MAIN_BOT_TOKEN
    NONINTERACTIVE=1 ASSUME_YES=1 OPT_SKIP_DNS=1 OPT_TOKEN_FILE="" OPT_DOMAIN="$d" OPT_ADMIN_DOMAIN="$a" OPT_EMAIL="$mail"
    OPT_TG="$(bk_settings_get "$work/settings.env" MELORIN_BOOTSTRAP_ADMIN_TELEGRAM_ID)"
    OPT_STORE_NAME="$(bk_settings_get "$work/settings.env" MELORIN_BOOTSTRAP_MAIN_STORE_NAME)"
    do_install ) || { err "The installation did not finish. Fix the reason above and run the same 'melorin move' again."; return 1; }
  installed
}

# The restore engine is inside the images, and get.sh may just have fetched newer files than they were built from (an older installation
# moved with the newest installer). Such a server is updated first: an old engine refuses newer backups and unknown options.
bk_move_current() {
  local files built
  files="$(sed -n '/^\[project\]/,/^\[tool/s/^version *= *"\([^"]*\)".*/\1/p' "$APP_DIR/apps/api/pyproject.toml" 2>/dev/null | head -n1)"
  built="$(compose run -T --rm --no-deps api python -c 'from melorin._version import __version__; print(__version__)' </dev/null 2>/dev/null | tail -n1 | tr -d '\r')"
  [[ "$files" =~ ^[0-9]+\.[0-9]+\.[0-9]+ && "$built" =~ ^[0-9]+\.[0-9]+\.[0-9]+ && "$files" != "$built" ]] || return 0
  bk_move_title "Updating this server first (it runs $built, the files here are $files)"
  do_update || { err "The update did not finish. Fix the reason above ('melorin update'), then run the same 'melorin move' again."; return 1; }
}

do_move() {
  local src="" idf="" mode=ask yes="${ASSUME_YES:-0}"
  while [ $# -gt 0 ]; do
    case "$1" in
      -h|--help|help) usage_move; return 0 ;;
      --identity) shift; idf="$(bk_path "${1:-}")" ;;
      --domains) shift; mode="${1:-}"; [[ "$mode" =~ ^(ask|keep-old)$ ]] || { err "--domains takes 'ask' or 'keep-old'"; return 2; } ;;
      --yes|-y) yes=1 ;;
      -*) err "unknown option: $1"; usage_move >&2; return 2 ;;
      *) src="$1" ;;
    esac
    shift
  done
  if [ "$yes" != 1 ] && { [ "${NONINTERACTIVE:-0}" = 1 ] || ! bk_is_tty; }; then
    err "melorin move asks questions and needs a terminal (unattended: add --yes)."; usage_move >&2; return 2
  fi

  local found kind="" value="" def work rc=0
  if [ -z "$src" ]; then
    def="$(bk_move_newest_kit)"
    bk_move_title "MOVE TO THIS SERVER"
    echo "  Give ONE of these:"
    echo "    - the transfer file made on the OLD server with:  melorin export      (easiest)"
    echo "    - the OLD server's address, e.g. root@203.0.113.7                    (fetched over SSH)"
    echo "    - a backup file (.mbk.age) you already copied here"
    while true; do
      bk_ask "File or address${def:+ [$def]} (q = stop): " src || return 0
      [[ ! "$src" =~ ^[Qq]$ ]] || { UI_CANCELLED=1; info "Nothing was changed."; return 0; }
      [ -n "$src" ] || src="$def"
      [ -n "$src" ] || continue
      found="$(bk_move_source "$src")" && break
      err "Not a transfer file, a backup file or a server address: $src"
    done
  else
    found="$(bk_move_source "$src")" || { err "Not found, or not a transfer file / backup file / server address: $src"; return 1; }
  fi
  kind="${found%% *}"; value="${found#* }"

  work="$(umask 077; mktemp -d)" || return 1
  _do_move "$kind" "$value" "$work" "$idf" "$mode" "$yes" || rc=$?
  rm -rf "$work"   # keys and settings do not stay in a temporary folder
  return "$rc"
}

_do_move() { # _do_move KIND VALUE WORK IDENTITY DOMAINS YES
  local kind="$1" value="$2" work="$3" idf="$4" mode="$5" yes="$6" fresh=0 bundle old_key="" args=()
  bk_move_collect "$kind" "$value" "$work" "$idf" || return 1
  # shellcheck disable=SC2012  # our own names
  bundle="$(ls -1 "$work"/melorin-*.mbk.age 2>/dev/null | sort | tail -n1)"
  [ -n "$bundle" ] || { err "No backup file was found in what was brought over."; return 1; }
  if [ -z "$idf" ] && [ -f "$work/age-identity.txt" ]; then idf="$work/age-identity.txt"; fi
  # a bare backup file: keep looking where IT lies, not in the temporary copy
  [ "$kind" != bundle ] || bundle="$value"

  if ! installed; then bk_move_install "$work" "$mode" || return 1; fresh=1
  else
    bk_paused && { err "This system is already PAUSED after a restore. Run 'melorin resume' (or 'melorin restore --rollback') first."; return 1; }
    bk_move_current || return 1
  fi

  # The old key is needed later for the old server's backups: keep one copy in a known place (the temporary folder is removed).
  if [ -n "$idf" ]; then
    ( umask 077; mkdir -p "$BK_MOVE_DIR" && { [ "$idf" -ef "$BK_MOVE_DIR/old-server-key.txt" ] || cp "$idf" "$BK_MOVE_DIR/old-server-key.txt"; } ) || return 1
    chmod 700 "$BK_MOVE_DIR"
    old_key="$BK_MOVE_DIR/old-server-key.txt"
    args+=(--identity "$old_key")
  fi

  bk_move_title "Restoring (paused: the bots and background jobs stay down until you say so)"
  # A server that was installed a minute ago holds nothing to lose: no RESTORE to type there, and its domains are the chosen ones.
  if [ "$fresh" = 1 ]; then args+=(--domain keep); fi
  BK_NEXT_HOLD=1; BK_NEXT=()
  if ! BK_CONFIRMED="$([ "$fresh" = 1 ] || [ "$yes" = 1 ] && echo 1 || echo 0)" do_restore --from "$bundle" "${args[@]}" --start-paused; then
    BK_NEXT_HOLD=0
    [ "$kind" != bundle ] || { [ -z "$old_key" ] || rm -f "$old_key"; }
    echo; warn "The move did not finish (the reason is above). The old server is unchanged; if you stopped it, start it there with: cd /opt/melorin && docker compose start api worker backup telegram_main telegram_reseller"
    return 1
  fi
  BK_NEXT_HOLD=0
  # an account made by an install on THIS server (just now, or earlier) is gone once another server's database is in place
  if [ "$fresh" = 1 ] || [ "${BK_NEXT[2]:-0}" = 1 ] || [ "${BK_NEXT[3]:-0}" = 1 ]; then
    bk_move_mark_credentials "${CRED_FILE:-/root/melorin-credentials.txt}"
  fi
  [ -n "$old_key" ] || old_key="$APP_DIR/secrets/backup/age-identity.txt"

  bk_settings_apply "$work/settings.env"
  if [ "$BK_APPLIED" -gt 0 ]; then
    info "Copied $BK_APPLIED setting(s) of the old server into .env (bot token, alerts, ...)."
    bk_locked bk_up_all --force-recreate >/dev/null 2>&1 || warn "Could not recreate the containers with the new settings: melorin apply"
  elif [ ! -s "$work/settings.env" ]; then
    warn "A bare backup carries no settings: set the bot token here (melorin -> Settings -> Bot token)."
  fi

  bk_move_title "Health check"
  do_status
  local paused=1
  if [ "$yes" != 1 ]; then
    echo
    echo "  Start the bots and background jobs now? Only if the OLD server is switched off (or was stopped):"
    echo "  two servers with one bot token make Telegram answer 409."
    if confirm "Start them now?" n && do_resume --yes; then paused=0; fi
  fi
  [ "${#BK_NEXT[@]}" -gt 0 ] || BK_NEXT=("$old_key" 1 0 1 0)
  BK_NEXT[1]="$paused"
  bk_next_steps "${BK_NEXT[@]}"
  [ "$kind" != kit ] || echo "  The transfer file holds your key and bot token; delete it now:  rm $value"
}

# Called by the restore when it succeeded: shows the box for a backup that came from another server (or a paused restore), or keeps the
# facts for `melorin move`, which shows it at its end.
bk_next_offer() { # bk_next_offer IDENTITY PAUSED KEY_ACTION SAME_ADDRESS
  local idf="$1" paused="$2" key_action="$3" same="${4:-0}" own="$APP_DIR/secrets/backup/age-identity.txt" foreign_key=0 added=0
  [ "$key_action" != add_previous ] || added=1
  if [ -s "$own" ] && [ "$(bk_secrets_sha "$idf")" != "$(bk_secrets_sha "$own")" ]; then foreign_key=1; fi
  [ "$paused" = 1 ] || [ "$added" = 1 ] || [ "$foreign_key" = 1 ] || return 0
  if [ "${BK_NEXT_HOLD:-0}" = 1 ]; then BK_NEXT=("$idf" "$paused" "$added" "$foreign_key" "$same"); return 0; fi
  bk_next_steps "$idf" "$paused" "$added" "$foreign_key" "$same"
}

bk_next_steps() { # bk_next_steps IDENTITY PAUSED KEY_ADDED FOREIGN_KEY SAME_ADDRESS
  local idf="$1" paused="$2" added="$3" foreign_key="$4" same="${5:-0}" n=0 ip
  ip="$(server_ip)" || ip=""
  bk_move_title "WHAT TO DO NOW"
  bk_step() { n=$((n + 1)); printf '  %s) %s\n' "$n" "$1"; }
  bk_step "If the OLD server still runs, switch it off or keep its bots stopped: two servers on one bot token make Telegram answer 409."
  bk_step "Point the DNS records here: $(env_get MELORIN_DOMAIN) and $(env_get MELORIN_ADMIN_DOMAIN) -> ${ip:-the public IP of this server}"
  echo "     Reseller stores with their own domain need those records moved here too."
  [ "$paused" != 1 ] || bk_step "Then start the bots and background jobs:   melorin resume"
  if [ "$same" != 1 ]; then
    bk_step "If this address differs from the old server's: reconnect the live events of each PasarGuard panel that uses them"
    echo "     (admin panel -> the panel -> live events -> rotate secret) and update the payment gateway and Google / Telegram login."
  fi
  if [ "$added" = 1 ] || [ "$foreign_key" = 1 ]; then
    bk_step "Sign in to the admin panel with the OLD server's accounts: its database replaced the one made during this install."
    echo "     Same password as there, and the same authenticator code if that was on."
  fi
  bk_step "Make the first backup from this server:    melorin backup now"
  if [ "$foreign_key" = 1 ]; then
    bk_step "Save THIS server's backup key:             melorin backup key"
    echo "     Keep the old server's key too: the backups made there open only with it."
    case "$idf" in "$APP_DIR/secrets/backup/"*) ;; *) bk_step "When it is saved elsewhere, remove the copy used here:   rm $idf" ;; esac
  fi
  [ "$added" != 1 ] || bk_step "Later, re-encrypt the stored secrets with this server's key:   cd $APP_DIR && docker compose exec api python -m melorin.cli rotate-encryption-key"
  bk_rule
  unset -f bk_step
}
