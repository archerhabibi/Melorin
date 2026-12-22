#!/usr/bin/env bash
# shellcheck shell=bash
# Moving to a new server: the guided path (`melorin move`, menu Backups -> 6) and the "what now" box after a restore of a backup that
# came from another server.
#
# The guide can fetch the two files itself over SSH (the operator types the old server's password once): a fresh backup is made there and
# copied here with its key; the old server is stopped only when the operator asks for that. Or it only prints the commands to run there
# and waits. Either way it then calls the normal restore with --start-paused, so the domain choice, the checks and the way back are the
# restore's own.
#
# A backup does NOT carry .env: only the data-encryption key(s), the signing secret and (on request) the domains are taken over. The bot
# token and the other settings typed into the old .env have to be set here, and the guide says so before anything is stopped.
#
# Sourced by melorin.sh after lib/backup_cli.sh (do_restore, bk_path, bk_is_tty, bk_ssh_addr), lib/backup_domains.sh and
# lib/backup_pause.sh. installed, env_get, server_ip, do_status, info, ok, warn, err and APP_DIR are melorin.sh's.

BK_MOVE_DIR="${BK_MOVE_DIR:-/root/melorin-move}"   # where the guide expects the two files from the old server

bk_rule() { printf '  %s\n' "--------------------------------------------------------------------------------"; }
bk_move_title() { echo; bk_rule; printf '  %s%s%s\n' "${CB:-}" "$1" "${C0:-}"; bk_rule; }
bk_move_wait() { # bk_move_wait PROMPT -> 1 when the operator wants to stop (q, or end of input)
  local a
  read -r -p "$1 (q = stop here): " a || return 1
  [[ ! "$a" =~ ^[Qq]$ ]]
}
bk_secrets_sha() { grep '^AGE-SECRET-KEY-' "$1" 2>/dev/null | sha256sum; }   # compares two key files without ever showing a key

# The newest backup file in the folder: the name carries the UTC time, so the last one by name is the newest (scp resets mtimes).
# shellcheck disable=SC2012  # our own melorin-<UTC>.mbk.age names: no spaces, no newlines
bk_move_newest() { ls -1 "$BK_MOVE_DIR"/melorin-*.mbk.age 2>/dev/null | sort | tail -n1; }

bk_move_ask_file() { # bk_move_ask_file LABEL DEFAULT -> prints the absolute path of an existing file; 1 when the operator stops
  local label="$1" def="$2" c f
  while true; do
    read -r -p "$label${def:+ [$def]}: " c || return 1
    [[ ! "$c" =~ ^[Qq]$ ]] || return 1
    [ -n "$c" ] || c="$def"
    [ -n "$c" ] || { warn "Give the path of the file (q = stop here)."; continue; }
    f="$(bk_path "$c")"
    if [ -f "$f" ]; then printf '%s\n' "$f"; return 0; fi
    err "File not found: $f"
  done
}

# Brings the newest state of the OLD server here over SSH: a fresh backup made there and the key that opens it, into BK_MOVE_DIR. One
# shared SSH connection, so the password is typed once. Nothing there is stopped unless STOP=1. The key is never printed.
bk_move_fetch() { # bk_move_fetch HOST STOP(0|1) -> 0: BK_FETCHED is the bundle, $BK_MOVE_DIR/age-identity.txt its key
  local host="$1" stop="$2" sock out="" name="" dir="" app="" scp_host rc=0
  local -a opt
  BK_FETCHED=""
  ( umask 077; mkdir -p "$BK_MOVE_DIR" ) && chmod 700 "$BK_MOVE_DIR" || return 1
  sock="$(mktemp -d)" || return 1
  opt=(-o ControlMaster=auto -o "ControlPath=$sock/s" -o ControlPersist=900 -o ConnectTimeout=20)
  scp_host="$host"; [[ "$host" != *:* ]] || scp_host="[$host]"
  info "Connecting to root@$host (type ITS root password; answer 'yes' if ssh asks about the fingerprint)..."
  out="$(ssh "${opt[@]}" "root@$host" "bash -s -- $stop" <<'REMOTE'
main() {
  set -eu
  export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
  cli="$(command -v melorin)" || { echo "Melorin is not installed on that server." >&2; exit 3; }
  app="$(dirname "$(readlink -f "$cli")")"
  cd "$app"
  [ -s secrets/backup/age-identity.txt ] || { echo "The backup key is not on that server (it was removed there)." >&2; exit 4; }
  if [ "$1" = 1 ]; then
    echo ">> Stopping the old server's bots, background jobs and panel..." >&2
    docker compose stop telegram_main telegram_reseller worker backup api >&2
  fi
  echo ">> Making a fresh backup on the old server..." >&2
  log="$(melorin backup now 2>&1)" || { printf '%s\n' "$log" >&2; exit 5; }
  name="$(printf '%s\n' "$log" | sed -n 's/.*backup succeeded: \(melorin-[0-9TZ-]*\.mbk\.age\).*/\1/p' | head -n1)"
  [ -n "$name" ] || { printf '%s\n' "$log" >&2; exit 5; }
  dir="$(mktemp -d /root/melorin-export.XXXXXX)"
  melorin backup download "$name" "$dir" >&2
  printf 'MELORIN-FETCH %s %s %s\n' "$name" "$dir" "$app"
}
main "$@" </dev/null
REMOTE
)" || rc=$?
  if [ "$rc" = 0 ]; then
    read -r _ name dir app <<<"$(printf '%s\n' "$out" | grep '^MELORIN-FETCH ' | tail -n1)"
    # these three come from the other machine: only the expected shapes may reach a path or a command
    if [[ "$name" =~ ^melorin-[0-9]{8}T[0-9]{6}Z(-[0-9]+)?\.mbk\.age$ && "$dir" =~ ^/root/melorin-export\.[A-Za-z0-9]+$ && "$app" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
      info "Copying the backup and its key..."
      scp "${opt[@]}" "root@$scp_host:$dir/$name" "$BK_MOVE_DIR/$name" \
        && ( umask 077; scp "${opt[@]}" "root@$scp_host:$app/secrets/backup/age-identity.txt" "$BK_MOVE_DIR/age-identity.txt" ) \
        && chmod 600 "$BK_MOVE_DIR/age-identity.txt" || rc=1
      ssh "${opt[@]}" "root@$host" "rm -rf -- '$dir'" </dev/null || warn "The temporary copy stayed on the old server: $dir"
    else
      err "The old server did not say which backup it made."; rc=1
    fi
  fi
  ssh "${opt[@]}" -O exit "root@$host" </dev/null >/dev/null 2>&1 || true
  rm -rf "$sock"
  [ "$rc" = 0 ] || return 1
  BK_FETCHED="$BK_MOVE_DIR/$name"
}

usage_move() {
  cat <<'HELP'
melorin move
  Guided move of a Melorin installation to THIS server. It can fetch a fresh backup and its key from the old server over SSH (or show
  the commands to copy them yourself), then restores paused: the bots and jobs stay down until 'melorin resume'. Needs a terminal.
  Unattended: melorin restore --from FILE --identity OLD-KEY-FILE --start-paused --yes
HELP
}

do_move() {
  case "${1:-}" in
    -h|--help|help) usage_move; return 0 ;;
    "") ;;
    *) err "unknown option: $1"; usage_move >&2; return 2 ;;
  esac
  installed || { err "Not installed yet. Install Melorin on this server first (melorin install), then run: melorin move"; return 1; }
  if [ "${NONINTERACTIVE:-0}" = 1 ] || ! bk_is_tty; then err "The guide asks questions and needs a terminal."; usage_move >&2; return 2; fi

  local old="" host port from="" idf="" old_host="" answer="" stop=0 fetched=0
  bk_move_title "MOVE FROM ANOTHER SERVER - to this one, in 5 steps"
  echo "  Before you start:"
  echo "   - A backup carries the database, the uploaded files and the encryption key, but NOT the .env file. Set here what you set there:"
  echo "     the bot token (melorin -> 3) Edit .env), and anything you added by hand (payment OCR key, alerts, off-site backup address)."
  echo "   - Everything on THIS server is replaced by the old server's data."
  echo
  read -r -p "Address of the OLD server, IP or name (Enter to skip): " old || return 0
  if [[ -n "$old" && ! "$old" =~ ^[A-Za-z0-9._:-]+$ ]]; then warn "That is not a host name or an IP address; the commands show OLD-SERVER."; old=""; fi
  old_host="$old"
  old="${old:-OLD-SERVER}"
  [[ "$old" != *:* ]] || old="[$old]"

  if [ -n "$old_host" ] && command -v ssh >/dev/null && command -v scp >/dev/null; then
    echo
    echo "  This server can fetch a fresh backup and its key from $old over SSH; you only type the old server's root password."
    read -r -p "Fetch them for you? [Y/n] (n = show the commands to run yourself): " answer || return 0
    [[ ! "$answer" =~ ^[Qq]$ ]] || return 0
    if [[ ! "$answer" =~ ^[Nn] ]]; then
      echo
      echo "  Moving for real? 'y' stops the OLD server's store, panel and bots BEFORE the backup, so nothing is written after it."
      echo "  Just Enter is a rehearsal: the old server keeps running (what happens there afterwards is not in this backup)."
      read -r -p "Stop the old server first? [y/N]: " answer || return 0
      [[ ! "$answer" =~ ^[Qq]$ ]] || return 0
      [[ ! "$answer" =~ ^[Yy] ]] || stop=1
      bk_move_title "Steps 1 to 3 of 5 - fetching from the old server"
      if bk_move_fetch "$old_host" "$stop"; then
        fetched=1; from="$BK_FETCHED"; idf="$BK_MOVE_DIR/age-identity.txt"
        ok "Fetched: $from"
      else
        warn "Fetching over SSH did not work (the reason is above). Copy the files yourself instead:"
        [ "$stop" != 1 ] || warn "If the old server was already stopped, start it there with: cd /opt/melorin && docker compose start api worker backup telegram_main telegram_reseller"
      fi
    fi
  fi

  if [ "$fetched" != 1 ]; then
    bk_move_title "Step 1 of 5 - on the OLD server: stop writing, then take the last backup"
    cat <<EOF
  Run these on the OLD server. From the first line on, its store, panel and bots are offline: nothing may be written after the backup.

      cd /opt/melorin
      docker compose stop telegram_main telegram_reseller worker backup api
      melorin backup now
      mkdir -p $BK_MOVE_DIR
      melorin backup download NAME $BK_MOVE_DIR        # NAME: the one 'backup now' printed

  Changed your mind later? On the old server: docker compose start api worker backup telegram_main telegram_reseller
EOF
    bk_move_wait "Press Enter when the last backup is made" || return 0

    bk_move_title "Step 2 of 5 - bring the backup file and the old key to THIS server"
    read -r host port <<<"$(bk_ssh_addr)"
    cat <<EOF
  Run these in another terminal on THIS server (ssh asks for the old server's password):

      mkdir -p -m 700 $BK_MOVE_DIR
      scp 'root@$old:$BK_MOVE_DIR/melorin-*.mbk.age' $BK_MOVE_DIR/
      scp root@$old:/opt/melorin/secrets/backup/age-identity.txt $BK_MOVE_DIR/

  Or copy both through your computer (WinSCP, FileZilla, scp) into $BK_MOVE_DIR on this server (root@$host, port $port).
  If you removed the key from the old server, use the copy you saved.
EOF
    bk_move_wait "Press Enter when both files are here" || return 0

    bk_move_title "Step 3 of 5 - the two files"
    from="$(bk_move_ask_file "Backup file" "$(bk_move_newest)")" || { info "Stopped; nothing was changed here."; return 0; }
    idf="$BK_MOVE_DIR/age-identity.txt"; [ -f "$idf" ] || idf=""
    idf="$(bk_move_ask_file "Key file of the OLD server" "$idf")" || { info "Stopped; nothing was changed here."; return 0; }
  fi

  bk_move_title "Step 4 of 5 - restore (paused: the bots and jobs stay down until you say so)"
  echo "  The backup is checked first; nothing changes before you type RESTORE. If the old server had other domains you are asked which to keep."
  BK_NEXT_HOLD=1; BK_NEXT=()
  if ! do_restore --from "$from" --identity "$idf" --start-paused; then
    BK_NEXT_HOLD=0
    echo; warn "The restore did not finish (the reason is above)."
    [ "$fetched" = 1 ] && [ "$stop" != 1 ] || warn "The old server can be started again there with: cd /opt/melorin && docker compose start api worker backup telegram_main telegram_reseller"
    return 1
  fi
  BK_NEXT_HOLD=0
  # a cancelled restore returns non-zero above; a finished one has left what the box needs
  [ "${#BK_NEXT[@]}" -gt 0 ] || return 0

  bk_move_title "Step 5 of 5 - health check"
  do_status
  bk_next_steps "${BK_NEXT[@]}"
}

# Called by the restore when it succeeded: shows the box for a backup that came from another server (or a paused restore), or keeps the
# facts for the guide, which shows it after its health check.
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
